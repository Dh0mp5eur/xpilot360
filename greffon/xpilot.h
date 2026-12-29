#ifndef XPILOT_H
#define XPILOT_H

#include <stdint.h>

// La zone memoire que le PC lit et commande par XBDM, a l'adresse du symbole xpilot_zone dans l'ELF.
// Tout changement de cette structure : augmenter XPILOT_VERSION et corriger pc/zone.py.

#define XPILOT_SIGNATURE "XPILOT1"
#define XPILOT_DOSSIER   "\\Device\\Harddisk0\\Partition1\\xpilot360"

enum {
	XPILOT_VERSION = 7,

	XPILOT_ATTENTE_S = 15, // rien n'est fait avant
	XPILOT_STABLE_S = 60,  // au bout de ce compte, le demarrage est juge reussi
	XPILOT_ECHECS_MAX = 2, // demarrages rates de suite avant le demarrage minimal

	XPILOT_TOURS_PAR_S = 10,   // le greffon regarde les ordres et le jeu a ce rythme
	XPILOT_HORLOGE_HZ = 49875000, // mesure par xSDK ; le noyau annonce 50 MHz
	XPILOT_DUREE_MAX_S = 600,
	XPILOT_LIGNES = XPILOT_DUREE_MAX_S + 1,
	XPILOT_HEURES = 1024, // puissance de deux

	XPILOT_PAS = 32, // etapes d'une suite d'appuis
	XPILOT_PAS_MAX_MS = 10000,
	XPILOT_SUITE_MAX_MS = 60000,
	XPILOT_LECTEURS = 16,

	XPILOT_RANGEES_MAX = 64,
	XPILOT_COPIE_GARDE_S = 60, // la memoire est rendue au bout de ce temps, meme si le PC se tait
};

enum { XPILOT_ETAT_ATTENTE = 0, XPILOT_ETAT_EN_COURS = 1, XPILOT_ETAT_STABLE = 2 };
enum { XPILOT_PALIER_MINIMAL = 0, XPILOT_PALIER_NORMAL = 1 };

// Ce que le PC peut demander.
enum { XPILOT_ORDRE_REPOS = 1, XPILOT_ORDRE_VERIFIER = 2, XPILOT_ORDRE_MESURER = 3,
	XPILOT_ORDRE_VERIFIER_MANETTE = 4, // n'ecrit rien dans XAM
	XPILOT_ORDRE_ECOUTER = 5,          // compte les lectures de la manette pendant ordre_duree_s
	XPILOT_ORDRE_APPUYER = 6,          // joue pas[] ; ordre_duree_s est le nombre d'etapes
	XPILOT_ORDRE_COPIER = 7,           // l'image affichee ; ordre_duree_s : premiere rangee x 256 + nombre de rangees
	XPILOT_ORDRE_LIBERER = 8,          // rend la memoire de la copie
};

enum {
	XPILOT_OK = 1,
	XPILOT_REFUS_ORDRE = 2,       // ordre mal forme
	XPILOT_REFUS_MINIMAL = 3,     // demarrage minimal
	XPILOT_REFUS_OCCUPE = 4,      // une mesure est en cours
	XPILOT_REFUS_NOYAU = 5,       // autre version du noyau
	XPILOT_REFUS_ADRESSE = 6,     // fonction pas a sa place ; detail : numero, lu, attendu
	XPILOT_REFUS_INSTRUCTION = 7, // detail : adresse, lu, attendu
	XPILOT_REFUS_JEU = 8,         // aucun programme en cours
	XPILOT_REFUS_XBOX1 = 9,       // jeu de la premiere Xbox
	XPILOT_REFUS_INERTE = 10,     // un retrait a echoue : redemarrer
	XPILOT_REFUS_INSCRIPTION = 11, // le noyau n'a pas pris l'inscription
	XPILOT_REFUS_MANETTE = 12,     // pas de vraie manette en joueur 1
	XPILOT_REFUS_PLACE = 13,       // la place du relais n'est pas vide ; detail : adresse, lu
	XPILOT_REFUS_DROITS = 14,      // le relais n'a pas les memes droits que la fonction
	XPILOT_REFUS_ECRITURE = 15,    // XAM relu different apres l'ecriture
	XPILOT_REFUS_MEMOIRE = 16,     // pas assez de memoire libre ; detail : octets demandes, pages libres du jeu, du systeme
	XPILOT_REFUS_SURFACE = 17,     // affichage inattendu ; detail : adresse, largeur, hauteur
};

enum { XPILOT_MODE_REPOS = 0, XPILOT_MODE_ECOUTE = 1, XPILOT_MODE_INERTE = 2 };
enum { XPILOT_FIN_AUCUNE = 0, XPILOT_FIN_DUREE = 1, XPILOT_FIN_ARRET = 2, XPILOT_FIN_JEU = 3, XPILOT_FIN_DEPASSE = 4,
	XPILOT_FIN_ILLISIBLE = 5 }; // l'image n'est a aucun endroit que le processeur peut lire
enum { XPILOT_MANETTE_REPOS = 0, XPILOT_MANETTE_ECOUTE = 1, XPILOT_MANETTE_INERTE = 2, XPILOT_MANETTE_APPUIE = 3 };
enum { XPILOT_COPIE_REPOS = 0, XPILOT_COPIE_ATTEND = 1, XPILOT_COPIE_INERTE = 2, XPILOT_COPIE_PRETE = 3 };

typedef struct {
	uint32_t heure; // les 32 bits bas de l'horloge
	uint32_t images;
} XpilotLigne;

typedef struct {
	uint32_t joueur;
	uint32_t options;
	uint32_t appelant; // adresse de retour
	uint32_t lectures; // 0 : place libre
} XpilotLecteur;

typedef struct {
	uint32_t ms;
	uint16_t boutons; // comme INPUT_GAMEPAD
	uint8_t gachettes[2];
	int16_t sticks[4];
} XpilotPas;

typedef struct {
	// Identique depuis la version 1.
	char signature[8];
	uint32_t version;
	uint32_t taille;
	uint32_t etat;
	uint32_t palier;
	uint32_t compteur;      // une fois par seconde environ, apres l'attente
	uint32_t echecs;        // demarrages rates de suite avant celui-ci
	int32_t erreur_fichier; // derniere erreur du petit fichier des demarrages, 0 si aucune

	// Ecrit par le PC seul : d'abord les quatre mots, puis ordre_numero, un seul octet, qui valide.
	uint32_t ordre;
	uint32_t ordre_duree_s;
	uint32_t ordre_inverse;
	uint32_t ordre_duree_inverse;
	uint8_t ordre_numero;
	uint8_t libre[3];

	// Reponse : ordre_fait recoit ordre_numero apres tout le reste.
	uint32_t ordre_fait;
	uint32_t resultat;
	uint32_t detail[3];

	uint32_t mode;
	uint64_t horloge; // a chaque tour, pour la comparer a celle du PC

	// La derniere mesure ; a lire quand mode n'est plus ECOUTE.
	uint32_t mesure; // le numero de l'ordre qui l'a lancee, 0 si aucune
	uint32_t fin;
	uint32_t images;
	uint32_t lignes;
	uint64_t premiere;
	uint64_t derniere;
	uint32_t ecart_max;
	uint32_t autres; // notifications d'un autre numero

	// Le fil du greffon peut etre retarde par ceux du programme en cours (vu a l'essai 2).
	uint32_t tour_max; // plus long temps entre deux tours depuis le demarrage, par l'horloge
	uint32_t retards;  // tours arrives plus d'une seconde apres le precedent
	XpilotLigne ligne[XPILOT_LIGNES];
	uint32_t heure[XPILOT_HEURES]; // image i (la premiere : 0) a heure[i % XPILOT_HEURES]

	// La manette, depuis la version 3.
	uint32_t manette_mode;
	uint32_t manette_ordre; // le numero de l'ordre qui l'a lancee
	uint32_t manette_fin;
	uint32_t manette_etape; // etapes finies
	uint32_t lectures;      // appels recus pendant l'ordre
	uint32_t ajouts;        // lectures ou un appui a ete ajoute
	uint32_t absentes;      // lectures sans manette connectee
	uint32_t guide;         // lectures sans ajout, le Guide etant ouvert
	XpilotLecteur lecteur[XPILOT_LECTEURS];
	XpilotPas pas[XPILOT_PAS]; // ecrit par le PC, avant l'ordre

	// La copie de l'image, depuis la version 4 ; a lire quand copie_mode est PRETE, puis ordre LIBERER.
	uint32_t copie_mode;
	uint32_t copie_ordre; // le numero de l'ordre qui l'a lancee
	uint32_t copie_fin;
	uint32_t copie_adresse;
	uint32_t copie_octets;
	uint32_t copie_premiere; // premiere rangee copiee
	uint32_t copie_largeur;  // points par ligne en memoire
	uint32_t copie_hauteur;
	uint32_t copie_colonnes; // points par ligne a l'ecran
	uint32_t copie_controle; // D1GRPH_CONTROL
	uint32_t copie_image;    // adresse de l'image copiee, pour la puce graphique
	uint32_t copie_droits;   // de la premiere page
	uint32_t copie_duree;    // le temps ou le jeu a attendu, par l'horloge
	uint32_t copie_vue;      // depuis la version 5 : adresse pour le processeur, moins copie_image
	uint32_t copie_pages[4]; // depuis la version 6 : pages libres, jeu puis systeme, avant puis apres avoir pris la memoire
	uint32_t copie_essais;   // depuis la version 7 : recommencee si l'image a change pendant la lecture
	uint32_t copie_ecarts;   // au dernier essai : 0 si l'image n'a pas change
} XpilotZone;

_Static_assert(__builtin_offsetof(XpilotZone, ordre) == 36, "le debut est celui de la version 1");
_Static_assert(__builtin_offsetof(XpilotZone, ordre_numero) == 52, "pc/zone.py");
_Static_assert(__builtin_offsetof(XpilotZone, ligne) == 136, "pc/zone.py");
_Static_assert(__builtin_offsetof(XpilotZone, manette_mode) == 9040, "la version 2 finissait la");
_Static_assert(__builtin_offsetof(XpilotZone, pas) == 9328, "pc/zone.py");
_Static_assert(sizeof(XpilotPas) == 16, "pc/zone.py");
_Static_assert(__builtin_offsetof(XpilotZone, copie_mode) == 9840, "la version 3 finissait la");
_Static_assert(sizeof(XpilotZone) == 9920, "pc/zone.py");

extern volatile XpilotZone xpilot_zone;

#endif
