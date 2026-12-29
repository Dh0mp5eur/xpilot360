#include "manette.h"

#include <stdbool.h>
#include <stddef.h>

#include "horloge.h"
#include "mesure.h"
#include "noyau17559.h"
#include "xpilot.h"
#include "xsdk/plugin.h"

enum {
	TICS_PAR_MS = XPILOT_HORLOGE_HZ / 1000,
	ATTENTE_RETRAIT_MS = 200,
	PLACE_MOTS = 32, // tout ce qui doit etre vide autour du relais
	RELAIS_MOTS = 6,
	ORIGINE = ADRESSE_RELAIS + 16, // dans le relais : la premiere instruction de XAM, puis le retour a la deuxieme
	LECTURES_MIN = 2,              // pour qu'un jeu lent ne manque pas une etape
	RETARD_MAX_MS = 500,           // au-dela, l'etape passe meme si personne ne lit
	MARGE_FIN_MS = 3000,
	TITRE_DEBUT = 0x82000000, // les programmes sont charges la
	TITRE_FIN = 0x90000000,
};
_Static_assert(XPILOT_HORLOGE_HZ % 1000 == 0, "TICS_PAR_MS");

typedef uint32_t (*Lire)(uint32_t joueur, uint32_t options, INPUT_STATE *etat);
static uint32_t sur_lecture(uint32_t joueur, uint32_t options, INPUT_STATE *etat);

// Lus par les fils du jeu.
static volatile uint32_t mode; // XPILOT_MANETTE_* ; REPOS : la fonction ne fait que passer la main
static XpilotPas pas[XPILOT_PAS];
static uint32_t nombre_pas;
static uint64_t limite; // plus aucun ajout ensuite, meme si le fil du greffon est en retard

// Avancement de la suite ; un seul fil a la fois y touche, les autres lisent etape.
static volatile uint32_t verrou;
static volatile uint32_t etape;
static uint64_t etape_debut;
static uint32_t etape_lectures;

// Le reste n'appartient qu'au fil du greffon.
static bool relais_pose;
static uint64_t debut;
static uint64_t duree;
static HANDLE jeu;
static uint32_t jeu_nom;

static volatile uint32_t *mot(uint32_t adresse)
{
	return (volatile uint32_t *)(uintptr_t)adresse;
}

static uint32_t saut(uint32_t de, uint32_t vers)
{
	return 0x48000000 | ((vers - de) & 0x03FFFFFC);
}

// Un mot de code : ecrit d'un coup, puis vu par tous les processeurs.
static void ecrire_code(uint32_t adresse, uint32_t valeur)
{
	*mot(adresse) = valeur;
	__asm__ volatile("dcbst 0,%0 ; sync ; icbi 0,%0 ; sync ; isync" : : "r"(adresse) : "memory");
}

static void noter(uint32_t joueur, uint32_t options, uint32_t appelant)
{
	for (uint32_t i = 0; i < XPILOT_LECTEURS; i++) {
		volatile XpilotLecteur *const l = &xpilot_zone.lecteur[i];
		if (!l->lectures && !__atomic_exchange_n(&l->lectures, 1, __ATOMIC_RELAXED)) {
			l->joueur = joueur;
			l->options = options;
			l->appelant = appelant;
			return;
		}
		if (l->joueur == joueur && l->options == options && l->appelant == appelant) {
			(void)__atomic_fetch_add(&l->lectures, 1, __ATOMIC_RELAXED);
			return;
		}
	}
}

// L'etape a jouer maintenant ; nombre_pas quand la suite est finie. Jamais d'attente : si un autre fil est deja la, on
// prend l'etape telle qu'elle est.
static uint32_t avancer(bool titre)
{
	const uint64_t maintenant = horloge();
	if (maintenant >= limite)
		return nombre_pas;
	if (!__atomic_exchange_n(&verrou, 1, __ATOMIC_ACQUIRE)) {
		const uint32_t i = etape;
		if (i < nombre_pas) {
			if (!etape_debut)
				etape_debut = maintenant;
			const uint64_t passe = maintenant - etape_debut;
			const uint64_t prevu = (uint64_t)pas[i].ms * TICS_PAR_MS;
			if (passe >= prevu &&
				(etape_lectures >= LECTURES_MIN || passe >= prevu + (uint64_t)RETARD_MAX_MS * TICS_PAR_MS)) {
				etape = i + 1;
				etape_debut = maintenant;
				etape_lectures = 0;
				xpilot_zone.manette_etape = i + 1;
			}
			if (titre)
				etape_lectures++;
		}
		__atomic_store_n(&verrou, 0, __ATOMIC_RELEASE);
	}
	return etape;
}

static int16_t plus_loin(int16_t a, int16_t b)
{
	const int32_t taille_a = a < 0 ? -a : a;
	const int32_t taille_b = b < 0 ? -b : b;
	return taille_a >= taille_b ? a : b;
}

// La vraie manette garde la main : on ne fait qu'ajouter.
static void ajouter(INPUT_STATE *etat, bool titre)
{
	const uint32_t i = avancer(titre);
	if (i >= nombre_pas)
		return;
	if (XamIsUIActive()) {
		(void)__atomic_fetch_add(&xpilot_zone.guide, 1, __ATOMIC_RELAXED);
		return;
	}
	const XpilotPas *const p = &pas[i];
	INPUT_GAMEPAD *const g = &etat->gamepad;
	etat->packet_number += i + 1; // l'etat a change : le numero aussi
	if (!p->boutons && !p->gachettes[0] && !p->gachettes[1] && !p->sticks[0] && !p->sticks[1] && !p->sticks[2] &&
		!p->sticks[3])
		return;
	(void)__atomic_fetch_add(&xpilot_zone.ajouts, 1, __ATOMIC_RELAXED);
	g->buttons |= p->boutons;
	if (p->gachettes[0] > g->left_trigger)
		g->left_trigger = p->gachettes[0];
	if (p->gachettes[1] > g->right_trigger)
		g->right_trigger = p->gachettes[1];
	g->thumb_lx = plus_loin(g->thumb_lx, p->sticks[0]);
	g->thumb_ly = plus_loin(g->thumb_ly, p->sticks[1]);
	g->thumb_rx = plus_loin(g->thumb_rx, p->sticks[2]);
	g->thumb_ry = plus_loin(g->thumb_ry, p->sticks[3]);
}

// Sur le fil du jeu, a la place de XamInputGetState : ni attente, ni fichier.
static uint32_t sur_lecture(uint32_t joueur, uint32_t options, INPUT_STATE *etat)
{
	const uint32_t resultat = ((Lire)(uintptr_t)ORIGINE)(joueur, options, etat);
	const uint32_t maintenant = mode;
	if (maintenant == XPILOT_MANETTE_REPOS)
		return resultat;
	const uint32_t appelant = (uint32_t)(uintptr_t)__builtin_return_address(0);
	(void)__atomic_fetch_add(&xpilot_zone.lectures, 1, __ATOMIC_RELAXED);
	noter(joueur, options, appelant);
	if (resultat != 0) {
		(void)__atomic_fetch_add(&xpilot_zone.absentes, 1, __ATOMIC_RELAXED);
		return resultat;
	}
	if (maintenant == XPILOT_MANETTE_APPUIE && etat && (joueur == 0 || (joueur & 0xFF) == 0xFF))
		ajouter(etat, appelant >= TITRE_DEBUT && appelant < TITRE_FIN);
	return 0;
}

static void preparer_relais(uint32_t *relais)
{
	const uint32_t nous = (uint32_t)(uintptr_t)sur_lecture;
	relais[0] = 0x3D600000 | nous >> 16;      // lis r11
	relais[1] = 0x616B0000 | (nous & 0xFFFF); // ori r11,r11
	relais[2] = 0x7D6903A6;                   // mtctr r11
	relais[3] = 0x4E800420;                   // bctr
	relais[4] = LIRE_MANETTE[0];              // mflr r12 : fait la meme chose n'importe ou
	relais[5] = saut(ORIGINE + 4, ADRESSE_LIRE_MANETTE + 4);
}

uint32_t manette_verifier(void)
{
	uint32_t resultat = verifier_version();
	if (resultat != XPILOT_OK)
		return resultat;
	HANDLE xam;
	void *adresse = NULL;
	if (XexGetModuleHandle("xam.xex", &xam) != 0 || !NT_SUCCESS(XexGetProcedureAddress(xam, 0x191, &adresse)))
		adresse = NULL;
	if ((uintptr_t)adresse != ADRESSE_LIRE_MANETTE)
		return refuser(XPILOT_REFUS_ADRESSE, 0x191, (uint32_t)(uintptr_t)adresse, ADRESSE_LIRE_MANETTE);
	resultat = comparer(ADRESSE_LIRE_MANETTE, LIRE_MANETTE, sizeof LIRE_MANETTE / 4);
	if (resultat != XPILOT_OK)
		return resultat;

	static uint32_t relais[PLACE_MOTS]; // des zeros la premiere fois
	if (relais_pose)
		preparer_relais(relais); // celui d'un ordre precedent
	if (comparer(ADRESSE_RELAIS, relais, PLACE_MOTS) != XPILOT_OK)
		return XPILOT_REFUS_PLACE;
	const uint32_t droits = MmQueryAddressProtect(ADRESSE_LIRE_MANETTE);
	const uint32_t droits_relais = MmQueryAddressProtect(ADRESSE_RELAIS);
	if (droits != droits_relais)
		return refuser(XPILOT_REFUS_DROITS, ADRESSE_RELAIS, droits_relais, droits);

	INPUT_STATE etat;
	const uint32_t branchee = ((Lire)(uintptr_t)ADRESSE_LIRE_MANETTE)(0, 0, &etat);
	return branchee == 0 ? XPILOT_OK : refuser(XPILOT_REFUS_MANETTE, 0, branchee, 0);
}

static bool poser(void)
{
	uint32_t relais[RELAIS_MOTS];
	preparer_relais(relais);
	if (!relais_pose) {
		relais_pose = true;
		for (uint32_t i = 0; i < RELAIS_MOTS; i++)
			ecrire_code(ADRESSE_RELAIS + 4 * i, relais[i]);
	}
	if (comparer(ADRESSE_RELAIS, relais, RELAIS_MOTS) != XPILOT_OK)
		return false;
	const uint32_t entree = saut(ADRESSE_LIRE_MANETTE, ADRESSE_RELAIS);
	ecrire_code(ADRESSE_LIRE_MANETTE, entree);
	return comparer(ADRESSE_LIRE_MANETTE, &entree, 1) == XPILOT_OK;
}

// Vrai si la premiere instruction de XAM est de nouveau la sienne. Le relais et notre fonction restent : un fil deja
// dedans en sort normalement.
static bool retirer(void)
{
	mode = XPILOT_MANETTE_REPOS;
	__atomic_thread_fence(__ATOMIC_SEQ_CST);
	// Si un autre greffon est passe apres nous, on ne touche pas a son travail.
	if (*mot(ADRESSE_LIRE_MANETTE) == saut(ADRESSE_LIRE_MANETTE, ADRESSE_RELAIS))
		ecrire_code(ADRESSE_LIRE_MANETTE, LIRE_MANETTE[0]);
	const int64_t attente = -(int64_t)ATTENTE_RETRAIT_MS * 10000;
	(void)KeDelayExecutionThread(KERNEL_MODE, 0, &attente);
	return *mot(ADRESSE_LIRE_MANETTE) == LIRE_MANETTE[0];
}

static uint32_t commencer(uint32_t numero, uint32_t nouveau, uint64_t duree_tics)
{
	uint32_t resultat = manette_verifier();
	if (resultat == XPILOT_OK)
		resultat = lire_jeu(&jeu, &jeu_nom);
	if (resultat != XPILOT_OK)
		return resultat;
	xpilot_zone.manette_ordre = numero;
	xpilot_zone.manette_fin = XPILOT_FIN_AUCUNE;
	xpilot_zone.manette_etape = 0;
	xpilot_zone.lectures = 0;
	xpilot_zone.ajouts = 0;
	xpilot_zone.absentes = 0;
	xpilot_zone.guide = 0;
	for (uint32_t i = 0; i < XPILOT_LECTEURS; i++) {
		xpilot_zone.lecteur[i].joueur = xpilot_zone.lecteur[i].options = xpilot_zone.lecteur[i].appelant = 0;
		xpilot_zone.lecteur[i].lectures = 0;
	}
	etape = 0;
	etape_debut = 0;
	etape_lectures = 0;
	debut = horloge();
	duree = duree_tics;
	limite = debut + duree_tics;
	__atomic_thread_fence(__ATOMIC_SEQ_CST);
	mode = nouveau;
	xpilot_zone.manette_mode = nouveau;
	if (poser())
		return XPILOT_OK;
	const uint32_t ou = xpilot_zone.detail[0];
	const uint32_t lu = xpilot_zone.detail[1];
	const uint32_t attendu = xpilot_zone.detail[2];
	xpilot_zone.manette_mode = retirer() ? XPILOT_MANETTE_REPOS : XPILOT_MANETTE_INERTE;
	return refuser(XPILOT_REFUS_ECRITURE, ou, lu, attendu);
}

uint32_t manette_ecouter(uint32_t numero, uint32_t duree_s)
{
	if (duree_s < 1 || duree_s > XPILOT_SUITE_MAX_MS / 1000)
		return XPILOT_REFUS_ORDRE;
	return commencer(numero, XPILOT_MANETTE_ECOUTE, (uint64_t)duree_s * XPILOT_HORLOGE_HZ);
}

uint32_t manette_appuyer(uint32_t numero, uint32_t nombre)
{
	if (nombre < 1 || nombre > XPILOT_PAS)
		return XPILOT_REFUS_ORDRE;
	uint32_t total = 0;
	for (uint32_t i = 0; i < nombre; i++) {
		pas[i] = xpilot_zone.pas[i]; // une copie : la zone peut changer ensuite
		if (pas[i].ms < 1 || pas[i].ms > XPILOT_PAS_MAX_MS || pas[i].boutons & INPUT_GAMEPAD_GUIDE)
			return XPILOT_REFUS_ORDRE;
		total += pas[i].ms;
	}
	if (total > XPILOT_SUITE_MAX_MS)
		return XPILOT_REFUS_ORDRE;
	nombre_pas = nombre;
	// Chaque etape peut deborder un peu : le jeu ne lit la manette qu'une fois par image.
	return commencer(numero, XPILOT_MANETTE_APPUIE,
		(uint64_t)(total + total / 4 + 100 * nombre + MARGE_FIN_MS) * TICS_PAR_MS);
}

void manette_tour(void)
{
	if (mode == XPILOT_MANETTE_REPOS)
		return;
	bool xbox1;
	if (*XexExecutableModuleHandle != jeu || lire_nom(&xbox1) != jeu_nom)
		manette_finir(XPILOT_FIN_JEU);
	else if (mode == XPILOT_MANETTE_APPUIE && etape >= nombre_pas)
		manette_finir(XPILOT_FIN_DUREE);
	else if (horloge() - debut >= duree)
		manette_finir(mode == XPILOT_MANETTE_APPUIE ? XPILOT_FIN_DEPASSE : XPILOT_FIN_DUREE);
}

void manette_finir(uint32_t raison)
{
	if (mode == XPILOT_MANETTE_REPOS)
		return;
	const bool retire = retirer();
	xpilot_zone.manette_fin = raison;
	__atomic_thread_fence(__ATOMIC_RELEASE); // le mode apres le reste, pour qui lit la zone
	xpilot_zone.manette_mode = retire ? XPILOT_MANETTE_REPOS : XPILOT_MANETTE_INERTE;
	xsdk_plugin_log("manette %u : fin %u, %u etapes, %u lectures, %u ajouts, %s", (unsigned)xpilot_zone.manette_ordre,
		(unsigned)raison, (unsigned)xpilot_zone.manette_etape, (unsigned)xpilot_zone.lectures,
		(unsigned)xpilot_zone.ajouts, retire ? "retiree" : "RETRAIT EN ECHEC");
}
