#include "capture.h"

#include <stdbool.h>
#include <stddef.h>

#include "horloge.h"
#include "journal.h"
#include "mesure.h"
#include "xpilot.h"

// Le fil du jeu copie lui-meme, quand VdSwap le previent : arrete la, il ne peut pas reprendre l'image affichee pour en
// dessiner une autre. Un jeu dont un autre fil dessine n'a pas cette garantie : copie_ecarts le dit.

enum {
	// Les registres de l'affichage, par mot : noms de xSDK, src/display.c. Tout portage xSDK les lit a cette adresse.
	REGISTRES = 0x7FC80000,
	D1GRPH_CONTROL = 0x1841,
	D1GRPH_PRIMARY_SURFACE_ADDRESS = 0x1844,
	D1GRPH_PITCH = 0x1848,
	D1GRPH_X_END = 0x184D,
	D1GRPH_Y_END = 0x184E,

	MEMOIRE_FIN = 0x20000000,
	PAGE = 0x1000,
	LIGNE_CACHE = 128,
	MORCEAU = 0x10000,
	LIGNES_PAR_RANGEE = 32,
	OCTETS_PAR_POINT = 4,
	COTE_MAX = 2048,
	OCTETS_MAX = 0x400000, // une image 1280x720 entiere (vu sans souci sur Driver 2) ; au-dela, par morceaux
	PAGES_RESERVE = 512,   // 2 Mo toujours laisses libres

	ATTENTE_IMAGE_S = 3,
	COPIE_MAX_S = 1,
	PUCE_FINIT_MS = 50, // trois images a 60 par seconde
	ESSAIS_MAX = 3,
	REPRISE_MAX_MS = 400,
	BLOQUEE_S = 10,
};

enum { ETAPE_REPOS, ETAPE_ARMEE, ETAPE_COPIE, ETAPE_FINIE };

static int sur_evenement(void *fiche, uint32_t evenement, const void *donnees);

static Fiche fiche = {.fonction = sur_evenement};
static volatile uint32_t etape; // armee puis copie : par le fil du jeu seul ; armee puis repos : par celui du greffon
static volatile uint32_t entrees;
static uint64_t *copie;
static uint64_t debut;
static HANDLE jeu;
static uint32_t jeu_nom;

static uint32_t registre(uint32_t numero)
{
	return ((const volatile uint32_t *)(uintptr_t)REGISTRES)[numero];
}

static uint32_t octets_par_rangee(void)
{
	return xpilot_zone.copie_largeur * LIGNES_PAR_RANGEE * OCTETS_PAR_POINT;
}

// La memoire physique se voit par trois endroits, selon la taille des pages demandees par le jeu (64 Ko, 16 Mo, 4 Ko) ;
// un seul est ouvert. Ce qu'il faut ajouter a l'adresse physique, ou 0 si aucun ne convient d'un bout a l'autre.
static uint32_t trouver_vue(uint32_t physique, uint32_t octets)
{
	static const uint32_t VUES[] = {0xA0000000, 0xC0000000, 0xE0000000 - PAGE};
	for (uint32_t v = 0; v < sizeof VUES / sizeof VUES[0]; v++) {
		uint32_t i = 0;
		while (i < octets) {
			const void *const page = (const void *)(uintptr_t)(VUES[v] + physique + i);
			if (!MmIsAddressValid(page) || MmGetPhysicalAddress(page) != physique + i)
				break;
			i += PAGE;
		}
		if (i >= octets)
			return VUES[v];
	}
	return 0;
}

// Le processeur garde de vieux morceaux de ce que la puce graphique a redessine (vu sur un autre projet) : les oublier.
static void oublier_cache(uint32_t adresse, uint32_t octets)
{
	if (xpilot_zone.copie_droits & (PAGE_NOCACHE | PAGE_WRITECOMBINE))
		return;
	for (uint32_t i = 0; i < octets; i += LIGNE_CACHE)
		__asm__ volatile("dcbf 0,%0" : : "r"(adresse + i) : "memory");
	__asm__ volatile("sync" : : : "memory");
}

static uint32_t lire_image(uint64_t depart, uint32_t *adresse_lue)
{
	const uint32_t image = registre(D1GRPH_PRIMARY_SURFACE_ADDRESS);
	const uint32_t octets = xpilot_zone.copie_octets;
	const uint32_t physique = image + xpilot_zone.copie_premiere * octets_par_rangee();
	xpilot_zone.copie_image = image;
	if (registre(D1GRPH_PITCH) != xpilot_zone.copie_largeur || registre(D1GRPH_Y_END) != xpilot_zone.copie_hauteur ||
		image % PAGE || image >= MEMOIRE_FIN || physique + octets > MEMOIRE_FIN)
		return XPILOT_FIN_ILLISIBLE;
	const uint32_t vue = trouver_vue(physique, octets);
	xpilot_zone.copie_vue = vue;
	if (!vue)
		return XPILOT_FIN_ILLISIBLE;
	const uint32_t adresse = vue + physique;
	xpilot_zone.copie_droits = MmQueryAddressProtect(adresse);
	oublier_cache(adresse, octets);
	// Par 8 octets : sans cache, c'est le nombre de lectures qui coute.
	const volatile uint64_t *const de = (const volatile uint64_t *)(uintptr_t)adresse;
	for (uint32_t i = 0; i < octets / 8; i++) {
		if (i % (MORCEAU / 8) == 0 && horloge() - depart > (uint64_t)COPIE_MAX_S * XPILOT_HORLOGE_HZ)
			return XPILOT_FIN_DEPASSE;
		copie[i] = de[i];
	}
	*adresse_lue = adresse;
	return XPILOT_FIN_DUREE;
}

// Un mot par ligne de cache : combien ont change depuis la copie ?
static uint32_t compter_ecarts(uint32_t adresse)
{
	const uint32_t octets = xpilot_zone.copie_octets;
	const volatile uint64_t *const de = (const volatile uint64_t *)(uintptr_t)adresse;
	uint32_t ecarts = 0;
	oublier_cache(adresse, octets);
	for (uint32_t i = 0; i < octets / 8; i += LIGNE_CACHE / 8)
		ecarts += copie[i] != de[i];
	return ecarts;
}

// Arreter le jeu n'arrete pas la puce graphique : elle finit les ordres deja recus, et reprend parfois l'image affichee
// pour la suivante pendant la lecture (Dead or Alive 4, 29/12/2026). La laisser finir, copier, puis verifier.
static uint32_t copier(void)
{
	const uint64_t depart = horloge();
	uint32_t essais = 0, ecarts;
	do {
		const uint64_t debut_attente = horloge();
		while (horloge() - debut_attente < (uint64_t)PUCE_FINIT_MS * XPILOT_HORLOGE_HZ / 1000) {
		}
		uint32_t adresse;
		const uint32_t fin = lire_image(depart, &adresse);
		if (fin != XPILOT_FIN_DUREE)
			return fin;
		ecarts = compter_ecarts(adresse);
		xpilot_zone.copie_essais = ++essais;
		xpilot_zone.copie_ecarts = ecarts;
	} while (ecarts && essais < ESSAIS_MAX && horloge() - depart < (uint64_t)REPRISE_MAX_MS * XPILOT_HORLOGE_HZ / 1000);
	xpilot_zone.copie_duree = (uint32_t)(horloge() - depart);
	return XPILOT_FIN_DUREE;
}

// Sur le fil du jeu, sous le verrou du noyau.
static int sur_evenement(void *la_fiche, uint32_t evenement, const void *donnees)
{
	(void)la_fiche;
	(void)donnees;
	(void)__atomic_fetch_add(&entrees, 1, __ATOMIC_RELAXED);
	uint32_t attendue = ETAPE_ARMEE;
	if (evenement != EVENEMENT_IMAGE ||
		!__atomic_compare_exchange_n(&etape, &attendue, ETAPE_COPIE, false, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED))
		return 0;
	xpilot_zone.copie_fin = copier();
	__atomic_store_n(&etape, ETAPE_FINIE, __ATOMIC_RELEASE);
	return 0;
}

static void mode(uint32_t nouveau)
{
	__atomic_thread_fence(__ATOMIC_RELEASE); // le mode apres le reste, pour qui lit la zone
	xpilot_zone.copie_mode = nouveau;
}

static void rendre_memoire(void)
{
	mode(XPILOT_COPIE_REPOS);
	xpilot_zone.copie_adresse = 0;
	if (copie && MmIsAddressValid(copie)) {
		noter("copie %u : rend la memoire", (unsigned)xpilot_zone.copie_ordre);
		MmFreePhysicalMemory(0, copie);
	}
	copie = NULL;
}

static bool pages_libres(volatile uint32_t *jeu_libre, volatile uint32_t *systeme_libre)
{
	static MM_QUERY_STATISTICS_RESULT etat; // statique : pas de memset dans un greffon
	etat.size = sizeof etat;
	const bool lu = NT_SUCCESS(MmQueryStatistics(&etat));
	*jeu_libre = lu ? etat.title.available_pages : 0;
	*systeme_libre = lu ? etat.system.available_pages : 0;
	return lu;
}

// La reserve qui paie (celle du jeu ou du systeme) n'est pas connue d'avance : l'une doit suffire, puis celle qui a baisse
// doit garder PAGES_RESERVE, sinon tout est rendu aussitot.
static bool prendre_memoire(uint32_t octets)
{
	volatile uint32_t *const pages = xpilot_zone.copie_pages;
	const uint32_t besoin = octets / PAGE + PAGES_RESERVE;
	pages[2] = pages[3] = 0;
	const bool lu = pages_libres(&pages[0], &pages[1]);
	noter("copie : demande %u octets ; pages libres : jeu %u, systeme %u", (unsigned)octets, (unsigned)pages[0],
		(unsigned)pages[1]);
	if (!lu || (pages[0] < besoin && pages[1] < besoin))
		return false;
	copie = MmAllocatePhysicalMemoryEx(0, octets, PAGE_READWRITE, 0, UINT32_MAX, 0);
	if (!copie)
		return false;
	if (pages_libres(&pages[2], &pages[3]) && (pages[2] >= pages[0] || pages[2] >= PAGES_RESERVE) &&
		(pages[3] >= pages[1] || pages[3] >= PAGES_RESERVE)) {
		noter("copie : memoire prise a %08X ; pages libres : jeu %u, systeme %u", (unsigned)(uintptr_t)copie,
			(unsigned)pages[2], (unsigned)pages[3]);
		return true;
	}
	noter("copie : memoire trop chere, rendue ; pages libres : jeu %u, systeme %u", (unsigned)pages[2], (unsigned)pages[3]);
	MmFreePhysicalMemory(0, copie);
	copie = NULL;
	return false;
}

// Plus personne ne copie : se retire. La memoire n'est rendue que si plus aucun appel n'arrive.
static void retirer(void)
{
	noter("copie %u : se retire", (unsigned)xpilot_zone.copie_ordre);
	const bool retiree = fiche_retirer(&fiche, &entrees);
	const uint32_t fin = xpilot_zone.copie_fin;
	etape = ETAPE_REPOS;
	if (!retiree)
		mode(XPILOT_COPIE_INERTE);
	else if (fin == XPILOT_FIN_DUREE)
		mode(XPILOT_COPIE_PRETE);
	else
		rendre_memoire();
	noter("copie %u : fin %u, image %08X %ux%u, vue %08X, droits %X, %u octets, duree %u, %u essais, %u ecarts, %s",
		(unsigned)xpilot_zone.copie_ordre, (unsigned)fin, (unsigned)xpilot_zone.copie_image,
		(unsigned)xpilot_zone.copie_largeur, (unsigned)xpilot_zone.copie_hauteur, (unsigned)xpilot_zone.copie_vue, (unsigned)xpilot_zone.copie_droits,
		(unsigned)xpilot_zone.copie_octets, (unsigned)xpilot_zone.copie_duree,
		(unsigned)xpilot_zone.copie_essais, (unsigned)xpilot_zone.copie_ecarts, retiree ? "retiree" : "RETRAIT EN ECHEC");
}

static void renoncer(uint32_t raison)
{
	uint32_t attendue = ETAPE_ARMEE;
	if (!__atomic_compare_exchange_n(&etape, &attendue, ETAPE_REPOS, false, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED))
		return; // le jeu vient de commencer la copie
	xpilot_zone.copie_fin = raison;
	retirer();
}

uint32_t capture_commencer(uint32_t numero, uint32_t premiere, uint32_t rangees)
{
	uint32_t resultat = mesure_verifier();
	if (resultat == XPILOT_OK)
		resultat = lire_jeu(&jeu, &jeu_nom);
	if (resultat != XPILOT_OK)
		return resultat;

	const uint32_t largeur = registre(D1GRPH_PITCH);
	const uint32_t hauteur = registre(D1GRPH_Y_END);
	const uint32_t total = (hauteur + LIGNES_PAR_RANGEE - 1) / LIGNES_PAR_RANGEE;
	if (!largeur || largeur > COTE_MAX || largeur % LIGNES_PAR_RANGEE || !hauteur || hauteur > COTE_MAX ||
		premiere >= total)
		return refuser(XPILOT_REFUS_SURFACE, registre(D1GRPH_PRIMARY_SURFACE_ADDRESS), largeur, hauteur);
	xpilot_zone.copie_largeur = largeur;
	xpilot_zone.copie_hauteur = hauteur;
	xpilot_zone.copie_colonnes = registre(D1GRPH_X_END);
	xpilot_zone.copie_controle = registre(D1GRPH_CONTROL);
	xpilot_zone.copie_premiere = premiere;
	const uint32_t place = OCTETS_MAX / octets_par_rangee();
	if (rangees > total - premiere)
		rangees = total - premiere;
	const uint32_t octets = (rangees < place ? rangees : place) * octets_par_rangee();
	if (!prendre_memoire(octets))
		return refuser(XPILOT_REFUS_MEMOIRE, octets, xpilot_zone.copie_pages[0], xpilot_zone.copie_pages[1]);
	xpilot_zone.copie_adresse = (uint32_t)(uintptr_t)copie;
	xpilot_zone.copie_octets = octets;
	xpilot_zone.copie_ordre = numero;
	xpilot_zone.copie_fin = XPILOT_FIN_AUCUNE;
	xpilot_zone.copie_image = 0;
	xpilot_zone.copie_droits = 0;
	xpilot_zone.copie_vue = 0;
	xpilot_zone.copie_duree = 0;
	xpilot_zone.copie_essais = 0;
	xpilot_zone.copie_ecarts = 0;
	mode(XPILOT_COPIE_ATTEND);
	noter("copie %u : s'inscrit", (unsigned)numero);
	if (!fiche_ajouter(&fiche)) {
		xpilot_zone.copie_fin = XPILOT_FIN_ARRET;
		retirer();
		return refuser(XPILOT_REFUS_INSCRIPTION, (uint32_t)(uintptr_t)&fiche, fiche.precedent, fiche.suivant);
	}
	noter("copie %u : inscrite, image %08X %ux%u, attend le jeu", (unsigned)numero,
		(unsigned)registre(D1GRPH_PRIMARY_SURFACE_ADDRESS), (unsigned)largeur, (unsigned)hauteur);
	debut = horloge();
	__atomic_store_n(&etape, ETAPE_ARMEE, __ATOMIC_RELEASE);
	return XPILOT_OK;
}

void capture_tour(void)
{
	const uint32_t en_cours = xpilot_zone.copie_mode;
	if (en_cours != XPILOT_COPIE_ATTEND && en_cours != XPILOT_COPIE_PRETE)
		return;
	const uint64_t passe = horloge() - debut;
	bool xbox1;
	const bool change = *XexExecutableModuleHandle != jeu || lire_nom(&xbox1) != jeu_nom;
	if (en_cours == XPILOT_COPIE_PRETE) {
		if (change || passe > (uint64_t)XPILOT_COPIE_GARDE_S * XPILOT_HORLOGE_HZ)
			rendre_memoire();
		return;
	}
	const uint32_t vue = __atomic_load_n(&etape, __ATOMIC_ACQUIRE);
	if (vue == ETAPE_FINIE)
		retirer();
	else if (vue == ETAPE_COPIE && passe > (uint64_t)BLOQUEE_S * XPILOT_HORLOGE_HZ)
		mode(XPILOT_COPIE_INERTE); // le verrou du noyau est encore pris : ne pas y toucher
	else if (change)
		renoncer(XPILOT_FIN_JEU);
	else if (passe > (uint64_t)ATTENTE_IMAGE_S * XPILOT_HORLOGE_HZ)
		renoncer(XPILOT_FIN_DEPASSE);
}

void capture_liberer(void)
{
	if (xpilot_zone.copie_mode == XPILOT_COPIE_ATTEND) {
		renoncer(XPILOT_FIN_ARRET);
		const int64_t attente = -(int64_t)10 * 10000;
		for (uint32_t i = 0; i < 200 && __atomic_load_n(&etape, __ATOMIC_ACQUIRE) == ETAPE_COPIE; i++)
			(void)KeDelayExecutionThread(KERNEL_MODE, 0, &attente);
		capture_tour();
	}
	if (xpilot_zone.copie_mode == XPILOT_COPIE_PRETE)
		rendre_memoire();
}
