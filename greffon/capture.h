#ifndef CAPTURE_H
#define CAPTURE_H

#include <stdint.h>

// Copier l'image affichee, sans « screenshot » de XBDM (NOTES.md).
// Rien du jeu ni du noyau n'est modifie. Tout ici s'appelle depuis le fil du greffon.

// Prend la memoire, puis attend l'image suivante du jeu. Une rangee : 32 lignes de l'image. Peut en copier moins :
// copie_octets le dit.
uint32_t capture_commencer(uint32_t numero, uint32_t premiere, uint32_t rangees);
// La copie faite, la garde jusqu'a capture_liberer, au plus XPILOT_COPIE_GARDE_S.
void capture_tour(void);
// Renonce a une copie attendue, ou rend la memoire.
void capture_liberer(void);

#endif
