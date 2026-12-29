#include "xpilot.h"

#include <stdbool.h>
#include <stddef.h>

#include "capture.h"
#include "journal.h"
#include "manette.h"
#include "mesure.h"

// Il attend, note son demarrage, ecrit une ligne de journal, puis compte les secondes et regarde si le PC a laisse un
// ordre dans la zone (NOTES.md). Sans ordre, il ne fait rien d'autre. Il n'a pas de reseau.

// Un seul caractere, '0' a '9' : les demarrages de suite qui n'ont pas atteint XPILOT_STABLE_S.
static const char DEMARRAGES[] = XPILOT_DOSSIER "\\demarrages.txt";

volatile XpilotZone xpilot_zone = {
	.signature = XPILOT_SIGNATURE,
	.version = XPILOT_VERSION,
	.taille = sizeof(XpilotZone),
};

static void attendre_ms(uint32_t ms)
{
	const int64_t duree = -(int64_t)ms * 10000; // negatif : a partir de maintenant, par 100 ns
	(void)KeDelayExecutionThread(KERNEL_MODE, 0, &duree);
}

static NTSTATUS ouvrir(HANDLE *fichier, uint32_t acces, uint32_t disposition)
{
	const ANSI_STRING nom = {
		.length = sizeof DEMARRAGES - 1, .maximum_length = sizeof DEMARRAGES, .pointer = DEMARRAGES};
	const OBJECT_ATTRIBUTES attributs = {.name = &nom};
	IO_STATUS_BLOCK bloc;
	return NtCreateFile(fichier, acces | SYNCHRONIZE, &attributs, &bloc, NULL, FILE_ATTRIBUTE_NORMAL, FILE_SHARE_READ,
		disposition, FILE_SYNCHRONOUS_IO_NONALERT | FILE_NON_DIRECTORY_FILE);
}

// Fichier absent : 0. Illisible ou abime : XPILOT_ECHECS_MAX, par prudence.
static uint32_t lire_echecs(void)
{
	HANDLE fichier;
	NTSTATUS statut = ouvrir(&fichier, GENERIC_READ, FILE_OPEN);
	if (statut == STATUS_OBJECT_NAME_NOT_FOUND || statut == STATUS_NO_SUCH_FILE)
		return 0;
	if (NT_SUCCESS(statut)) {
		char chiffre = 0;
		const uint64_t debut = 0;
		IO_STATUS_BLOCK bloc = {0};
		statut = NtReadFile(fichier, 0, NULL, NULL, &bloc, &chiffre, 1, &debut);
		(void)NtClose(fichier);
		if (NT_SUCCESS(statut) && bloc.information == 1 && chiffre >= '0' && chiffre <= '9')
			return (uint32_t)(chiffre - '0');
	}
	if (!NT_SUCCESS(statut))
		xpilot_zone.erreur_fichier = statut;
	return XPILOT_ECHECS_MAX;
}

// Remplace le caractere sans vider le fichier d'abord : une coupure ne le laisse pas vide.
static bool ecrire_echecs(uint32_t echecs)
{
	const char chiffre = (char)('0' + echecs);
	const uint64_t debut = 0;
	IO_STATUS_BLOCK bloc;
	HANDLE fichier;
	NTSTATUS statut = ouvrir(&fichier, GENERIC_WRITE, FILE_OPEN_IF);
	if (NT_SUCCESS(statut)) {
		statut = NtWriteFile(fichier, 0, NULL, NULL, &bloc, &chiffre, 1, &debut);
		if (NT_SUCCESS(statut))
			statut = NtFlushBuffersFile(fichier, &bloc);
		(void)NtClose(fichier);
	}
	if (!NT_SUCCESS(statut))
		xpilot_zone.erreur_fichier = statut;
	return NT_SUCCESS(statut);
}

static bool inerte(void)
{
	return xpilot_zone.mode == XPILOT_MODE_INERTE || xpilot_zone.manette_mode == XPILOT_MANETTE_INERTE ||
		xpilot_zone.copie_mode == XPILOT_COPIE_INERTE;
}

static uint32_t executer(uint32_t numero)
{
	const uint32_t ordre = xpilot_zone.ordre;
	const uint32_t duree_s = xpilot_zone.ordre_duree_s;
	if (xpilot_zone.ordre_inverse != ~ordre || xpilot_zone.ordre_duree_inverse != ~duree_s)
		return XPILOT_REFUS_ORDRE;
	if (xpilot_zone.palier == XPILOT_PALIER_MINIMAL)
		return XPILOT_REFUS_MINIMAL;
	if (inerte())
		return XPILOT_REFUS_INERTE;
	if (ordre == XPILOT_ORDRE_REPOS) {
		manette_finir(XPILOT_FIN_ARRET);
		mesure_finir(XPILOT_FIN_ARRET);
		capture_liberer();
		return inerte() ? XPILOT_REFUS_INERTE : XPILOT_OK;
	}
	// Les deux parties sont separees : on peut mesurer pendant une suite d'appuis.
	if (ordre >= XPILOT_ORDRE_VERIFIER_MANETTE && ordre <= XPILOT_ORDRE_APPUYER) {
		if (xpilot_zone.manette_mode != XPILOT_MANETTE_REPOS)
			return XPILOT_REFUS_OCCUPE;
		if (ordre == XPILOT_ORDRE_VERIFIER_MANETTE)
			return manette_verifier();
		return ordre == XPILOT_ORDRE_ECOUTER ? manette_ecouter(numero, duree_s) : manette_appuyer(numero, duree_s);
	}
	if (ordre == XPILOT_ORDRE_LIBERER) {
		capture_liberer();
		return inerte() ? XPILOT_REFUS_INERTE : XPILOT_OK;
	}
	// Une copie arrete le jeu : jamais pendant une mesure.
	if (xpilot_zone.mode == XPILOT_MODE_ECOUTE || xpilot_zone.copie_mode != XPILOT_COPIE_REPOS)
		return XPILOT_REFUS_OCCUPE;
	if (ordre == XPILOT_ORDRE_COPIER) {
		const uint32_t rangees = duree_s & 0xFF;
		if (duree_s > 0xFFFF || !rangees || rangees > XPILOT_RANGEES_MAX)
			return XPILOT_REFUS_ORDRE;
		return capture_commencer(numero, duree_s >> 8, rangees);
	}
	if (ordre == XPILOT_ORDRE_VERIFIER)
		return mesure_verifier();
	if (ordre == XPILOT_ORDRE_MESURER && duree_s >= 1 && duree_s <= XPILOT_DUREE_MAX_S)
		return mesure_commencer(numero, duree_s);
	return XPILOT_REFUS_ORDRE;
}

static void regarder_ordre(void)
{
	const uint32_t numero = xpilot_zone.ordre_numero;
	if (!numero || numero == xpilot_zone.ordre_fait)
		return;
	__atomic_thread_fence(__ATOMIC_ACQUIRE); // l'ordre apres son numero
	xpilot_zone.detail[0] = xpilot_zone.detail[1] = xpilot_zone.detail[2] = 0;
	noter("ordre %u recu : %u, duree %u", (unsigned)numero, (unsigned)xpilot_zone.ordre, (unsigned)xpilot_zone.ordre_duree_s);
	const uint32_t resultat = executer(numero);
	xpilot_zone.resultat = resultat;
	xsdk_plugin_log("ordre %u : %u, duree %u, resultat %u, detail %08X %08X %08X", (unsigned)numero,
		(unsigned)xpilot_zone.ordre, (unsigned)xpilot_zone.ordre_duree_s, (unsigned)resultat,
		(unsigned)xpilot_zone.detail[0], (unsigned)xpilot_zone.detail[1], (unsigned)xpilot_zone.detail[2]);
	__atomic_thread_fence(__ATOMIC_RELEASE); // la reponse avant son numero
	xpilot_zone.ordre_fait = numero;
}

// Ne revient jamais : revenir dechargerait le greffon.
void plugin_main(HANDLE module)
{
	(void)module;
	attendre_ms(XPILOT_ATTENTE_S * 1000);

	const uint32_t echecs = lire_echecs();
	xpilot_zone.echecs = echecs;
	// Ce demarrage compte comme rate jusqu'a preuve du contraire. S'il ne peut pas etre note : minimal aussi.
	const bool normal = echecs < XPILOT_ECHECS_MAX && ecrire_echecs(echecs + 1);
	xpilot_zone.palier = normal ? XPILOT_PALIER_NORMAL : XPILOT_PALIER_MINIMAL;
	if (normal) {
		journal_ouvrir();
		xsdk_plugin_log("xpilot360 version %u : demarrage, palier %u, echecs %u", (unsigned)XPILOT_VERSION,
			(unsigned)XPILOT_PALIER_NORMAL, (unsigned)echecs);
	}
	__atomic_thread_fence(__ATOMIC_RELEASE); // l'etat apres le reste, pour qui lit la zone
	xpilot_zone.etat = XPILOT_ETAT_EN_COURS;

	for (uint32_t tour = 1;; tour++) {
		attendre_ms(1000 / XPILOT_TOURS_PAR_S);
		mesure_tour();
		manette_tour();
		capture_tour();
		regarder_ordre();
		if (tour % XPILOT_TOURS_PAR_S)
			continue;
		const uint32_t compteur = xpilot_zone.compteur + 1;
		xpilot_zone.compteur = compteur;
		if (compteur == XPILOT_STABLE_S && ecrire_echecs(0))
			xpilot_zone.etat = XPILOT_ETAT_STABLE;
	}
}
