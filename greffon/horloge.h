#ifndef HORLOGE_H
#define HORLOGE_H

#include <stdint.h>

#ifdef XPILOT_TEST
uint64_t horloge(void); // celle du faux noyau, tests/guest.c
#else
// L'horloge du processeur, relue si sa moitie haute change entre-temps.
static inline uint64_t horloge(void)
{
	uint32_t haut, bas, encore;
	do {
		__asm__ volatile("mftbu %0" : "=r"(haut));
		__asm__ volatile("mftb %0" : "=r"(bas));
		__asm__ volatile("mftbu %0" : "=r"(encore));
	} while (haut != encore);
	return (uint64_t)haut << 32 | bas;
}
#endif

#endif
