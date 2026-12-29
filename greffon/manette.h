#ifndef MANETTE_H
#define MANETTE_H

#include <stdint.h>

// Ajouter les appuis du PC a ceux de la vraie manette, en detournant XamInputGetState par un seul mot (NOTES.md).
// Tout ici s'appelle depuis le fil du greffon.

// Controle tout, n'ecrit rien dans XAM. XPILOT_OK ou un refus.
uint32_t manette_verifier(void);
// Compte les lectures, n'ajoute rien.
uint32_t manette_ecouter(uint32_t numero, uint32_t duree_s);
// Joue les nombre premieres etapes de xpilot_zone.pas.
uint32_t manette_appuyer(uint32_t numero, uint32_t nombre);
// Retire le detournement a la fin, ou si le programme en cours change.
void manette_tour(void);
void manette_finir(uint32_t raison);

#endif
