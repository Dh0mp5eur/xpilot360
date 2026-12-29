#ifndef MESURE_H
#define MESURE_H

#include <stdbool.h>
#include <stdint.h>

#include "xsdk/kernel.h"

enum { EVENEMENT_IMAGE = 8 };

// Une inscription, dans la forme lue dans le code du noyau (NOTES.md). suivant et precedent designent d'autres
// « suivant ».
typedef struct {
	int (*fonction)(void *fiche, uint32_t evenement, const void *donnees);
	int32_t priorite;
	volatile uint32_t suivant;
	volatile uint32_t precedent;
} Fiche;
_Static_assert(__builtin_offsetof(Fiche, suivant) == 8 && sizeof(Fiche) == 16, "forme de la fiche");

// Compter les images : une fonction inscrite aupres du noyau, que VdSwap previent a chaque image (evenement 8).
// Aucune instruction du noyau n'est modifiee. Tout ici s'appelle depuis le fil du greffon.

// Compare le noyau a noyau17559.h ; XPILOT_OK ou un refus, detail rempli. N'inscrit rien.
uint32_t mesure_verifier(void);
// Verifie, puis s'inscrit. numero : celui de l'ordre.
uint32_t mesure_commencer(uint32_t numero, uint32_t duree_s);
// Une ligne par seconde ; termine la mesure a la fin de la duree ou si le programme en cours change.
void mesure_tour(void);
// Se retire, si une mesure est en cours.
void mesure_finir(uint32_t raison);

// Partages avec manette.c et capture.c.
// L'ajout du noyau ne controle pas les doublons : ne jamais ajouter une fiche deux fois. Faux : il ne l'a pas prise.
bool fiche_ajouter(Fiche *fiche);
// entrees : compte les appels recus. Vrai si plus aucun n'arrive.
bool fiche_retirer(Fiche *fiche, const volatile uint32_t *entrees);
uint32_t refuser(uint32_t resultat, uint32_t ou, uint32_t lu, uint32_t attendu);
uint32_t comparer(uint32_t adresse, const uint32_t *attendus, uint32_t nombre);
uint32_t verifier_version(void);
uint32_t lire_nom(bool *xbox1);
// Le programme en cours, ou un refus : aucun, ou la premiere Xbox.
uint32_t lire_jeu(HANDLE *jeu, uint32_t *nom);

#endif
