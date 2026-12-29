#include "mesure.h"

#include <stdbool.h>
#include <stddef.h>

#include "horloge.h"
#include "noyau17559.h"
#include "xpilot.h"
#include "xsdk/plugin.h"

enum {
	ATTENTE_RETRAIT_MS = 200,
	NOM_MAX = 256, // la place que le noyau donne a ExLoadedImageName
};

typedef void (*Inscrire)(Fiche *la_fiche, uint32_t ajouter);

static int sur_evenement(void *fiche, uint32_t evenement, const void *donnees);

static Fiche fiche = {.fonction = sur_evenement};
static volatile uint32_t compter; // 0 : la fonction sort sans rien noter
static volatile uint32_t entrees; // appels recus, meme quand compter est 0

// Le reste n'appartient qu'au fil du greffon.
static uint64_t debut;
static uint64_t prochaine_ligne;
static uint64_t duree;
static HANDLE jeu;
static uint32_t jeu_nom;

// Sur le fil du jeu, sous le verrou du noyau : ni attente, ni fichier, ni appel.
static int sur_evenement(void *la_fiche, uint32_t evenement, const void *donnees)
{
	(void)la_fiche;
	(void)donnees;
	(void)__atomic_fetch_add(&entrees, 1, __ATOMIC_RELAXED);
	if (!compter)
		return 0;
	if (evenement != EVENEMENT_IMAGE) {
		(void)__atomic_fetch_add(&xpilot_zone.autres, 1, __ATOMIC_RELAXED);
		return 0;
	}
	const uint64_t maintenant = horloge();
	const uint32_t image = __atomic_fetch_add(&xpilot_zone.images, 1, __ATOMIC_RELAXED);
	if (image == 0) {
		xpilot_zone.premiere = maintenant;
	} else {
		const uint64_t ecart = maintenant - xpilot_zone.derniere;
		if (ecart > xpilot_zone.ecart_max)
			xpilot_zone.ecart_max = ecart > UINT32_MAX ? UINT32_MAX : (uint32_t)ecart;
	}
	xpilot_zone.derniere = maintenant;
	xpilot_zone.heure[image % XPILOT_HEURES] = (uint32_t)maintenant;
	return 0;
}

uint32_t refuser(uint32_t resultat, uint32_t ou, uint32_t lu, uint32_t attendu)
{
	xpilot_zone.detail[0] = ou;
	xpilot_zone.detail[1] = lu;
	xpilot_zone.detail[2] = attendu;
	return resultat;
}

uint32_t comparer(uint32_t adresse, const uint32_t *attendus, uint32_t nombre)
{
	const volatile uint32_t *const lus = (const volatile uint32_t *)(uintptr_t)adresse;
	if (!MmIsAddressValid((const void *)lus) || !MmIsAddressValid((const void *)(lus + nombre - 1)))
		return refuser(XPILOT_REFUS_INSTRUCTION, adresse, 0, attendus[0]);
	for (uint32_t i = 0; i < nombre; i++) {
		const uint32_t lu = lus[i];
		if (lu != attendus[i])
			return refuser(XPILOT_REFUS_INSTRUCTION, adresse + 4 * i, lu, attendus[i]);
	}
	return XPILOT_OK;
}

uint32_t verifier_version(void)
{
	(void)refuser(0, 0, 0, 0);
	const XBOX_KRNL_VERSION *const v = XboxKrnlVersion;
	if (v->major != 2 || v->minor != 0 || v->build != 17559 || v->qfe != 0)
		return refuser(XPILOT_REFUS_NOYAU, v->major, v->build, 17559);
	return XPILOT_OK;
}

uint32_t mesure_verifier(void)
{
	static const struct {
		uint32_t numero;
		uint32_t adresse;
	} FONCTIONS[] = {
		{0x25B, ADRESSE_SWAP},
		{0x1B1, ADRESSE_PREVENIR},
		{0x1CD, ADRESSE_INSCRIRE},
		{0x125, ADRESSE_VERROU_PRENDRE}, // RtlEnterCriticalSection
		{0x130, ADRESSE_VERROU_RENDRE},  // RtlLeaveCriticalSection
		{0x05F, ADRESSE_REGION_ENTRER},  // KeEnterCriticalRegion
		{0x07D, ADRESSE_REGION_SORTIR},  // KeLeaveCriticalRegion
	};
	const uint32_t version = verifier_version();
	if (version != XPILOT_OK)
		return version;
	HANDLE noyau;
	if (XexGetModuleHandle("xboxkrnl.exe", &noyau) != 0)
		return refuser(XPILOT_REFUS_ADRESSE, 0, 0, 0);
	for (uint32_t i = 0; i < sizeof FONCTIONS / sizeof FONCTIONS[0]; i++) {
		void *adresse = NULL;
		if (!NT_SUCCESS(XexGetProcedureAddress(noyau, FONCTIONS[i].numero, &adresse)))
			adresse = NULL;
		if ((uintptr_t)adresse != FONCTIONS[i].adresse)
			return refuser(
				XPILOT_REFUS_ADRESSE, FONCTIONS[i].numero, (uint32_t)(uintptr_t)adresse, FONCTIONS[i].adresse);
	}
	const uint32_t resultat = comparer(DEBUT_NOTIFICATIONS, NOTIFICATIONS, sizeof NOTIFICATIONS / 4);
	return resultat != XPILOT_OK ? resultat : comparer(DEBUT_SWAP, SWAP, sizeof SWAP / 4);
}

static uint32_t minuscule(char c)
{
	return (uint8_t)(c >= 'A' && c <= 'Z' ? c + 'a' - 'A' : c);
}

// Un nombre qui change avec le chemin du programme en cours ; xbox1 : c'est l'emulateur de la premiere Xbox (xefu*.xex).
uint32_t lire_nom(bool *xbox1)
{
	const volatile char *const nom = ExLoadedImageName;
	uint32_t somme = 2166136261u;
	uint32_t derniers = 0;
	*xbox1 = false;
	for (uint32_t i = 0; i < NOM_MAX && nom[i]; i++) {
		const uint32_t c = minuscule(nom[i]);
		somme = (somme ^ c) * 16777619u;
		derniers = derniers << 8 | c;
		if (derniers == ('x' << 24 | 'e' << 16 | 'f' << 8 | 'u'))
			*xbox1 = true;
	}
	return somme;
}

uint32_t lire_jeu(HANDLE *en_cours, uint32_t *nom)
{
	bool xbox1;
	*en_cours = *XexExecutableModuleHandle;
	*nom = lire_nom(&xbox1);
	if (!*en_cours)
		return XPILOT_REFUS_JEU;
	return xbox1 ? XPILOT_REFUS_XBOX1 : XPILOT_OK;
}

static void inscrire(Fiche *la_fiche, uint32_t ajouter)
{
	((Inscrire)(uintptr_t)ADRESSE_INSCRIRE)(la_fiche, ajouter);
}

// La fiche est-elle dans la liste ? Vu de celle qui la precede.
static bool dans_la_liste(const Fiche *la_fiche)
{
	const volatile uint32_t *const avant = (const volatile uint32_t *)(uintptr_t)la_fiche->precedent;
	return avant && MmIsAddressValid((const void *)avant) && *avant == (uint32_t)(uintptr_t)&la_fiche->suivant;
}

bool fiche_ajouter(Fiche *la_fiche)
{
	inscrire(la_fiche, 1);
	return dans_la_liste(la_fiche);
}

bool fiche_retirer(Fiche *la_fiche, const volatile uint32_t *appels)
{
	inscrire(la_fiche, 0);
	const uint32_t avant = *appels;
	const int64_t attente = -(int64_t)ATTENTE_RETRAIT_MS * 10000;
	(void)KeDelayExecutionThread(KERNEL_MODE, 0, &attente);
	return *appels == avant && !dans_la_liste(la_fiche);
}

static bool retirer(void)
{
	compter = 0;
	__atomic_thread_fence(__ATOMIC_SEQ_CST);
	return fiche_retirer(&fiche, &entrees);
}

uint32_t mesure_commencer(uint32_t numero, uint32_t duree_s)
{
	if (xpilot_zone.mode != XPILOT_MODE_REPOS)
		return XPILOT_REFUS_OCCUPE;
	uint32_t resultat = mesure_verifier();
	if (resultat == XPILOT_OK)
		resultat = lire_jeu(&jeu, &jeu_nom);
	if (resultat != XPILOT_OK)
		return resultat;

	xpilot_zone.mesure = numero;
	xpilot_zone.fin = XPILOT_FIN_AUCUNE;
	xpilot_zone.images = 0;
	xpilot_zone.lignes = 0;
	xpilot_zone.premiere = 0;
	xpilot_zone.derniere = 0;
	xpilot_zone.ecart_max = 0;
	xpilot_zone.autres = 0;
	debut = horloge();
	prochaine_ligne = debut;
	duree = (uint64_t)duree_s * XPILOT_HORLOGE_HZ;
	xpilot_zone.mode = XPILOT_MODE_ECOUTE;
	__atomic_thread_fence(__ATOMIC_SEQ_CST);
	compter = 1;
	if (fiche_ajouter(&fiche))
		return XPILOT_OK;
	xpilot_zone.mode = retirer() ? XPILOT_MODE_REPOS : XPILOT_MODE_INERTE;
	return refuser(XPILOT_REFUS_INSCRIPTION, (uint32_t)(uintptr_t)&fiche, fiche.precedent, fiche.suivant);
}

void mesure_tour(void)
{
	const uint64_t maintenant = horloge();
	const uint64_t precedent = xpilot_zone.horloge;
	if (precedent) {
		const uint64_t tour = maintenant - precedent;
		if (tour > xpilot_zone.tour_max)
			xpilot_zone.tour_max = tour > UINT32_MAX ? UINT32_MAX : (uint32_t)tour;
		if (tour > XPILOT_HORLOGE_HZ)
			xpilot_zone.retards = xpilot_zone.retards + 1;
	}
	xpilot_zone.horloge = maintenant;
	if (xpilot_zone.mode != XPILOT_MODE_ECOUTE)
		return;
	bool xbox1;
	if (*XexExecutableModuleHandle != jeu || lire_nom(&xbox1) != jeu_nom) {
		mesure_finir(XPILOT_FIN_JEU);
		return;
	}
	if (maintenant >= prochaine_ligne && xpilot_zone.lignes < XPILOT_LIGNES) {
		const uint32_t ligne = xpilot_zone.lignes;
		xpilot_zone.ligne[ligne].images = xpilot_zone.images;
		xpilot_zone.ligne[ligne].heure = (uint32_t)horloge();
		xpilot_zone.lignes = ligne + 1;
		prochaine_ligne += XPILOT_HORLOGE_HZ;
		if (prochaine_ligne <= maintenant) // fil retarde : pas de lignes trop rapprochees ensuite
			prochaine_ligne = maintenant + XPILOT_HORLOGE_HZ;
	}
	if (maintenant - debut >= duree)
		mesure_finir(XPILOT_FIN_DUREE);
}

void mesure_finir(uint32_t raison)
{
	if (xpilot_zone.mode != XPILOT_MODE_ECOUTE)
		return;
	const bool retire = retirer();
	xpilot_zone.fin = raison;
	__atomic_thread_fence(__ATOMIC_RELEASE); // le mode apres le reste, pour qui lit la zone
	xpilot_zone.mode = retire ? XPILOT_MODE_REPOS : XPILOT_MODE_INERTE;
	xsdk_plugin_log("mesure %u : fin %u, %u images, %s", (unsigned)xpilot_zone.mesure, (unsigned)raison,
		(unsigned)xpilot_zone.images, retire ? "retiree" : "RETRAIT EN ECHEC");
}
