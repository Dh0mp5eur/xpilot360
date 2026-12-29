#ifndef JOURNAL_H
#define JOURNAL_H

#include "xsdk/plugin.h"

// Le journal du greffon. Fil du greffon seulement, jamais sous le verrou du noyau.

void journal_ouvrir(void);
// Force le journal sur le disque : la derniere ligne doit survivre a une console qui se fige.
void journal_vider(void);

// Une ligne, forcee sur le disque. A ecrire AVANT chaque etape risquee.
#define noter(...) (xsdk_plugin_log(__VA_ARGS__), journal_vider())

#endif
