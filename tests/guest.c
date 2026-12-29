/* Le vrai greffon (xpilot.c et plugin.c de xSDK) en PowerPC sous qemu, avec un faux noyau et un faux XBDM.
 *   guest <port, 0 sans reseau> <dossier> <acceleration> <arret a la seconde simulee, 0 jamais> [panne]
 * Chaque appel au noyau est ecrit avec la seconde simulee. L'arret est brutal, comme une console qui se bloque.
 * Pannes : creer, lire, ecrire, vider (l'appel echoue), fil (pas de fil d'execution).
 *
 * Le jeu : IMAGES images par seconde simulee (60 sans rien), sur un autre fil, par le VRAI code du noyau releve a
 * l'essai 1 (VdSwap, ajout, retrait, appels), pose a ses adresses. Seuls le verrou et la sauvegarde des registres sont
 * imites. NOYAU (plusieurs mots, separes par des virgules) :
 *   version, adresse, memoire, mot=<adresse>   le noyau n'est pas celui attendu
 *   sansjeu, xefu, change=<seconde>            le programme en cours
 *   sourd, inscription                         le retrait, ou l'ajout, reste sans effet
 *   fils                                       deux fils de plus appellent VdSwap sans arret
 *   retard=<seconde>                          le fil du greffon ne reprend la main que 4 s plus tard
 *   debranchee, tenu=<boutons>, droits, plein, autre, guide   la manette, voir XAM plus bas
 *   suite=<ms>/<boutons>/<stick lx>;...        les etapes, comme si le PC les avait ecrites
 *   portage, cache, peu=<octets>, lent, disparait   l'image affichee et sa copie, voir plus bas
 *   ordre=<ordre>:<duree>:<seconde>            comme si le PC le donnait a cette seconde (repetable) */
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <semaphore.h>
#include <signal.h>
#include <ucontext.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#include "horloge.h"
#include "noyau17559.h"
#include "xpilot.h"
#include "xsdk/kernel.h"

uint32_t xsdk_plugin_entry(HANDLE module, uint32_t reason, void *reserved);
const char xsdk_plugin_base[1];

static void avancer(double s);
static void bilan(void);
static const char *noyau_option(const char *nom);
static __thread int s_tenu;
static const char *s_dossier, *s_panne = "";
static double s_vitesse, s_arret, s_temps;

/* Une ligne, ecrite d'un seul coup : deux fils d'execution parlent. */
static void dire(const char *format, ...)
{
	char l[700]; va_list a;
	int n = snprintf(l, 20, "%g ", s_temps);
	va_start(a, format); n += vsnprintf(l + n, sizeof l - 30, format, a); va_end(a);
	l[n++] = '\n';
	if (write(1, l, (size_t)n) != n) _exit(3);
}
#define DIRE(...) dire(__VA_ARGS__)
#define MAL(...) (DIRE("ERREUR " __VA_ARGS__), _exit(3))

static int panne(const char *nom) { return !strcmp(s_panne, nom); }

NTSTATUS KeDelayExecutionThread(uint32_t mode, uint32_t alertable, const int64_t *duree)
{
	if (mode != KERNEL_MODE || alertable || *duree >= 0) MAL("attente");
	double s = -*duree / 1e7;
	static int en_retard;
	const char *tard = noyau_option("retard");
	if (tard && !en_retard && s_temps >= atof(tard)) { en_retard = 1; s += 4; }
	if (s_tenu) MAL("attente sous le verrou");
	if (s >= 1) DIRE("attendre %g", s);
	if (s_arret && s_temps + s >= s_arret) { s_temps = s_arret; bilan(); DIRE("coupure"); _exit(9); }
	usleep((useconds_t)(s * 1e6 / s_vitesse));
	avancer(s);
	return 0;
}

NTSTATUS NtCreateFile(HANDLE *h, uint32_t acces, const OBJECT_ATTRIBUTES *a, IO_STATUS_BLOCK *io, const uint64_t *alloc,
	uint32_t attributs, uint32_t partage, uint32_t disposition, uint32_t options)
{
	static const char DEBUT[] = XPILOT_DOSSIER "\\";
	char nom[300], ici[600];
	(void)io; (void)alloc;
	if (a->root_directory || a->name->length != strlen(a->name->pointer)) MAL("nom");
	memcpy(nom, a->name->pointer, a->name->length + 1);
	if (strncmp(nom, DEBUT, sizeof DEBUT - 1) || strchr(nom + sizeof DEBUT - 1, '\\')) MAL("fichier hors du dossier : %s", nom);
	if (attributs != FILE_ATTRIBUTE_NORMAL || partage != FILE_SHARE_READ || !(acces & SYNCHRONIZE)
		|| options != (FILE_SYNCHRONOUS_IO_NONALERT | FILE_NON_DIRECTORY_FILE)) MAL("options");
	if (disposition != FILE_OPEN && disposition != FILE_OPEN_IF) MAL("disposition %u : fichier vide ou remplace", disposition);
	int ecrit = (acces & GENERIC_WRITE) != 0;
	DIRE("ouvrir %s %s", ecrit ? "ecriture" : "lecture", nom + sizeof DEBUT - 1);
	if (panne("creer")) return STATUS_ACCESS_DENIED;
	snprintf(ici, sizeof ici, "%s/%s", s_dossier, nom + sizeof DEBUT - 1);
	int fd = open(ici, (ecrit ? O_RDWR : O_RDONLY) | (disposition == FILE_OPEN_IF ? O_CREAT : 0), 0644);
	if (fd < 0) return access(s_dossier, F_OK) ? STATUS_OBJECT_PATH_NOT_FOUND : errno == ENOENT ? STATUS_OBJECT_NAME_NOT_FOUND : STATUS_ACCESS_DENIED;
	*h = (HANDLE)fd;
	return 0;
}

NTSTATUS NtReadFile(HANDLE h, HANDLE e, void *r, void *c, IO_STATUS_BLOCK *io, void *b, uint32_t n, const uint64_t *at)
{
	(void)e; (void)r; (void)c;
	if (panne("lire")) return STATUS_IO_DEVICE_ERROR;
	ssize_t k = pread((int)h, b, n, (off_t)*at);
	if (k < 0) MAL("lecture");
	io->information = (uint32_t)k;
	return k ? 0 : STATUS_END_OF_FILE;
}

/* Des lignes ecrites, pas encore forcees sur le disque : interdit avant de prendre ou de rendre de la memoire. */
static int s_a_vider;
NTSTATUS NtWriteFile(HANDLE h, HANDLE e, void *r, void *c, IO_STATUS_BLOCK *io, const void *b, uint32_t n, const uint64_t *at)
{
	(void)e; (void)r; (void)c;
	if (panne("ecrire")) return STATUS_DISK_FULL;
	if (pwrite((int)h, b, n, (off_t)*at) != (ssize_t)n) MAL("ecriture");
	s_a_vider = 1;
	io->information = n;
	return 0;
}

NTSTATUS NtFlushBuffersFile(HANDLE h, IO_STATUS_BLOCK *io)
{
	(void)h; (void)io;
	s_a_vider = 0;
	return panne("vider") ? STATUS_IO_DEVICE_ERROR : 0;
}

NTSTATUS NtQueryInformationFile(HANDLE h, IO_STATUS_BLOCK *io, void *info, uint32_t n, uint32_t classe)
{
	(void)io;
	if (classe != FILE_NETWORK_OPEN_INFORMATION_CLASS || n != sizeof(FILE_NETWORK_OPEN_INFORMATION)) MAL("information");
	((FILE_NETWORK_OPEN_INFORMATION *)info)->end_of_file = (uint64_t)lseek((int)h, 0, SEEK_END);
	return 0;
}

NTSTATUS NtClose(HANDLE h)
{
	if (h != 0x7000 && close((int)h)) MAL("fermeture");
	return 0;
}

NTSTATUS DbgPrint(const char *f, ...) { (void)f; DIRE("DbgPrint"); return 0; }
int32_t _vsnprintf(char *b, uint32_t n, const char *f, va_list a) { return vsnprintf(b, n, f, a); }
void RtlInitializeCriticalSection(RTL_CRITICAL_SECTION *s) { (void)s; }
void RtlEnterCriticalSection(RTL_CRITICAL_SECTION *s) { (void)s; }
void RtlLeaveCriticalSection(RTL_CRITICAL_SECTION *s) { (void)s; }
void XexUnloadImageAndExitThread(HANDLE m, uint32_t c) { (void)m; (void)c; MAL("le greffon se decharge"); }

NTSTATUS ExCreateThread(HANDLE *h, uint32_t pile, uint32_t *id, void *x, void *f, void *c, uint32_t drapeaux)
{
	pthread_t t;
	(void)pile; (void)x;
	if (!(drapeaux & 2)) MAL("fil du jeu, pas du systeme");
	if (panne("fil")) return STATUS_NO_MEMORY;
	*h = 0x7000; *id = 1;
	return pthread_create(&t, 0, (void *(*)(void *))f, c) ? STATUS_NO_MEMORY : 0;
}

/* ---- le noyau et le jeu ---- */

enum { TETE_LISTE = 0x80170CE4, RAPPEL_XAM = 0x80183990, SAUVE_14 = 0x8010CB90, REND_14 = 0x8010CBE0 };
#define MOT(a) (*(volatile uint32_t *)(a))
static const uint64_t DEPART = 0x4FFF00000ull;    /* la moitie basse de l'horloge fait un tour pendant l'essai */

/* « nom » seul, ou ce qui suit « nom= » ; NULL si absent. */
static const char *noyau_option(const char *nom)
{
	const char *o = getenv("NOYAU");
	const size_t n = strlen(nom);
	for (; o && *o; o = strchr(o, ',') ? strchr(o, ',') + 1 : NULL)
		if (!strncmp(o, nom, n) && (o[n] == 0 || o[n] == ',' || o[n] == '=')) return o + n + (o[n] == '=');
	return NULL;
}

typedef struct { int (*fonction)(void *, uint32_t, const void *); int32_t priorite; uint32_t suivant, precedent; } Fiche;
static __thread uint64_t s_heure_image;
static pthread_mutex_t s_verrou;
static uint32_t s_xam, s_voisins, s_swaps, s_change, s_region;
static Fiche *s_notre;
static sem_t s_va, s_fini;
static double s_image_de, s_image_a;
static volatile HANDLE s_jeu = 0x1111;
const volatile HANDLE *const XexExecutableModuleHandle = &s_jeu;
static char s_nom[256] = "\\Device\\Harddisk0\\Partition1\\Jeux\\Un\\default.xex";
const char *const ExLoadedImageName = s_nom;
static XBOX_KRNL_VERSION s_version = { 2, 0, 17559, 0 };
const XBOX_KRNL_VERSION *const XboxKrnlVersion = &s_version;
struct { uint32_t a[10], taille[2], b[17], envoyees, c[80]; } present = { .taille = { 1280, 720 } };   /* comme xSDK */
_Static_assert(__builtin_offsetof(__typeof__(present), envoyees) == 0x74, "xpilot.py");

static uint64_t s_lenteur;
static void puce(double ms);
uint64_t horloge(void)
{
	if (s_tenu && noyau_option("portage")) {       /* le temps passe aussi pendant la copie */
		s_lenteur += XPILOT_HORLOGE_HZ / (noyau_option("lent") ? 5 : 2000);
		puce(s_lenteur * 1000.0 / XPILOT_HORLOGE_HZ);
		return s_heure_image + s_lenteur;
	}
	return s_heure_image ? s_heure_image : DEPART + (uint64_t)(s_temps * XPILOT_HORLOGE_HZ); }

static int rappel_xam(void *f, uint32_t e, const void *d) { (void)f; (void)d; if (e == 8) __sync_fetch_and_add(&s_xam, 1); return 0; }
static int rappel_voisin(void *f, uint32_t e, const void *d) { (void)f; (void)d; if (e == 8) __sync_fetch_and_add(&s_voisins, 1); return 0; }
static Fiche s_voisin[2] = { { .fonction = rappel_voisin, .priorite = 5 }, { .fonction = rappel_voisin, .priorite = -5 } };

static void verrou_prendre(void *v) { if ((uint32_t)v != 0x80170CEC || !s_region) MAL("verrou"); pthread_mutex_lock(&s_verrou); s_tenu++; }
static void verrou_rendre(void *v)
{
	(void)v;
	for (uint32_t x = MOT(TETE_LISTE); x != TETE_LISTE; x = MOT(x)) {
		Fiche *f = (Fiche *)(x - 8);
		if (f != &s_voisin[0] && f != &s_voisin[1]) {
			s_notre = f;
			if (noyau_option("inscription")) { MOT(f->precedent) = f->suivant; MOT(f->suivant + 4) = f->precedent; break; }
		}
	}
	s_tenu--; pthread_mutex_unlock(&s_verrou);
}
static void region_entrer(void) { __sync_fetch_and_add(&s_region, 1); }
static void region_sortir(void) { __sync_fetch_and_sub(&s_region, 1); }

static void sauter(uint32_t de, void *vers)
{
	const uint32_t v = (uint32_t)vers;
	MOT(de) = 0x3D600000 | v >> 16; MOT(de + 4) = 0x616B0000 | (v & 0xFFFF); MOT(de + 8) = 0x7D6903A6; MOT(de + 12) = 0x4E800420;
}

/* XAM : le VRAI code de XamInputGetState, releve a la seance 1. Autour, des imitations : la vraie manette (debranchee, ou
 * tenu=<boutons en hexa> enfonces), l'heure, le Guide (guide=<seconde>, ouvert 1 s). droits : le relais n'a pas les memes ;
 * plein : sa place est prise ; interne : seul le systeme lit la manette, pas le jeu ; autre : un autre greffon detourne la fonction apres nous, a 22 s. */
enum { APPEL_DU_JEU = 0x82000100, AUTRE = 0x82000200, DETOUR_AUTRE = 0x48000000 | (AUTRE - ADRESSE_LIRE_MANETTE) };
typedef uint32_t (*Lire)(uint32_t, uint32_t, INPUT_STATE *);
static int xam_joueur(uint32_t joueur, uint32_t masque, uint32_t *contexte) { (void)masque; *contexte = joueur; return joueur < 4 || joueur == 0xFF ? 0 : -1; }
static uint32_t xam_un(void) { return 1; }
static uint32_t vraie_manette(uint32_t contexte, uint32_t *paquet, INPUT_GAMEPAD *g, uint32_t *autre)
{
	(void)contexte; *autre = 0;
	if (noyau_option("debranchee")) return 0xC000009D;
	memset(g, 0, sizeof *g); *paquet = 77;
	if (noyau_option("tenu")) g->buttons = (uint16_t)strtoul(noyau_option("tenu"), 0, 16);
	return 0;
}
/* La seule instruction 64 bits du chemin, que qemu-ppc n'a pas : elle range une heure, sans effet ici. */
static void instruction(int n, siginfo_t *i, void *c)
{
	(void)i; ucontext_t *u = c;
	if (u->uc_mcontext.uc_regs->gregs[32] != 0x816F168C) { signal(n, SIG_DFL); return; }
	u->uc_mcontext.uc_regs->gregs[32] += 4;
}
uint32_t XamIsUIActive(void) { const char *g = noyau_option("guide"); return g && s_temps >= atof(g) && s_temps < atof(g) + 1; }
static unsigned s_rendus;
/* L'image affichee : trois images de 1280x720 en memoire, dessinees tour a tour ; les registres designent la precedente. Un mot par
 * page porte le numero de l'image. cache : cette memoire passe par le cache (vider ne se voit pas ici, voir test_xex.py) ; peu : pas plus de tant d'octets libres ;
 * lent : chaque lecture de l'horloge dure 0,2 s ; disparait : la memoire prise ne l'est plus, comme apres la fin d'un jeu. */
enum { IMAGE_OCTETS = 1280 * 736 * 4, IMAGES_EN_MEMOIRE = 3, PHYSIQUE = 0x10000000, PAS = 0x800000 };
/* grand : 1920x1080, comme Omni360. */
static uint32_t image_octets(void) { static uint32_t n; return n ? n : (n = noyau_option("grand") ? 1920 * 1088 * 4 : IMAGE_OCTETS); }
/* vue=c, vue=e : le jeu a demande d'autres pages que xSDK. trou : une page du milieu manque. */
static uint32_t vue(void)
{
	static uint32_t choisie;
	const char *v = choisie ? NULL : noyau_option("vue");
	return choisie ? choisie : (choisie = !v ? 0xA0000000u : *v == 'c' ? 0xC0000000u : 0xE0000000u - 0x1000);
}
#define VUE(i) (vue() + PHYSIQUE + (i) * (uint32_t)PAS)
#define REGISTRE(n) MOT(0x7FC80000u + 4 * (n))
static volatile uint32_t s_dessinee;
static void *s_pris, *s_rendue; static uint32_t s_pris_octets;
/* pages=<jeu>/<systeme> libres (20000 et 3000 sans rien) ; systeme : c'est cette reserve qui paie ; aveugle : pas de statistiques. */
NTSTATUS MmQueryStatistics(MM_QUERY_STATISTICS_RESULT *r)
{
	unsigned j = 20000, s = 3000;
	if (r->size != sizeof *r || sizeof *r != 104) MAL("statistiques");
	if (noyau_option("aveugle")) return STATUS_INVALID_PARAMETER;
	if (noyau_option("pages")) sscanf(noyau_option("pages"), "%u/%u", &j, &s);
	r->title.available_pages = j - (noyau_option("systeme") ? 0 : s_pris_octets / 4096);
	r->system.available_pages = s - (noyau_option("systeme") ? s_pris_octets / 4096 : 0);
	return 0;
}
void *MmAllocatePhysicalMemoryEx(uint32_t f, uint32_t n, uint32_t droits, uint32_t bas, uint32_t haut, uint32_t rang)
{ if (s_a_vider) MAL("journal pas vide avant MmAllocatePhysicalMemoryEx");
	if (f || droits != PAGE_READWRITE || bas || haut != UINT32_MAX || rang || !n || n % 4096 || s_pris || s_tenu) MAL("memoire demandee");
	if (noyau_option("peu") && n > strtoul(noyau_option("peu"), 0, 0)) return 0;
	s_pris = mmap(0, n, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0); s_pris_octets = n;
	return s_pris == MAP_FAILED ? 0 : s_pris;
}
void MmFreePhysicalMemory(uint32_t t, void *p) { if (s_a_vider) MAL("journal pas vide avant MmFreePhysicalMemory"); if (t || !p || p != s_pris || s_tenu) MAL("memoire rendue"); munmap(p, s_pris_octets); s_pris = 0; s_pris_octets = 0; s_rendus++; }
uint32_t MmGetPhysicalAddress(const void *a) { return ((uint32_t)a & 0x1FFFFFFF) + ((uint32_t)a >= 0xE0000000 ? 0x1000 : 0); }

static void poser_portage(void)
{
	if (mmap((void *)0x7FC86000, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0) != (void *)0x7FC86000) MAL("registres");
	if (!noyau_option("portage")) return;
	for (int i = 0; i < IMAGES_EN_MEMOIRE; i++) {
		if (mmap((void *)VUE(i), PAS, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0) != (void *)VUE(i)) MAL("images");
		for (uint32_t k = 0; k < image_octets() / 4; k++) MOT(VUE(i) + 4 * k) = k * 0x9E3779B1u;
	}
	REGISTRE(0x1841) = 2; REGISTRE(0x1844) = PHYSIQUE; REGISTRE(0x1848) = REGISTRE(0x184D) = 1280; REGISTRE(0x184E) = 720;
	if (noyau_option("controle")) REGISTRE(0x1841) = strtoul(noyau_option("controle"), 0, 16);
	if (noyau_option("tordu")) REGISTRE(0x1848) = 1300;
	if (noyau_option("grand")) REGISTRE(0x1848) = REGISTRE(0x184D) = 1920, REGISTRE(0x184E) = 1080;
}
static void dessiner(void)
{
	const uint32_t n = ++s_dessinee;
	for (uint32_t k = 0; k < image_octets(); k += 4096) MOT(VUE(n % IMAGES_EN_MEMOIRE) + k) = n;
	REGISTRE(0x1844) = PHYSIQUE + (n - 1) % IMAGES_EN_MEMOIRE * (uint32_t)PAS;
	s_lenteur = 0;
}
/* puce=<ms> : la puce graphique travaille encore <ms> apres VdSwap ; a la moitie, elle affiche l'image suivante, en cours
 * de dessin elle aussi. */
static void puce(double ms)
{
	static uint32_t finie, tour;
	const double fin = noyau_option("puce") ? atof(noyau_option("puce")) : 0;
	const uint32_t n = s_dessinee;
	if (!fin || finie == n) return;
	if (ms > fin / 2) REGISTRE(0x1844) = PHYSIQUE + n % IMAGES_EN_MEMOIRE * (uint32_t)PAS;
	const uint32_t la = REGISTRE(0x1844) - PHYSIQUE + vue() + PHYSIQUE, moitie = image_octets() / 2;
	if (ms < fin) { for (uint32_t k = tour++ % 16 * 0x10000; k < moitie; k += 0x100000) for (uint32_t i = 0; i < 0x10000; i += 4) MOT(la + moitie + k + i) = tour; return; }
	finie = n;
	for (int i = 0; i < IMAGES_EN_MEMOIRE; i++) for (uint32_t k = 0; k < image_octets(); k += 4) MOT(VUE(i) + k) = k % 4096 ? k / 4 * 0x9E3779B1u : n;
}
/* La copie prete : est-ce une seule image, au bon endroit ? */
static void regarder_copie(void)
{
	static uint32_t vue;
	const volatile XpilotZone *z = &xpilot_zone;
	if (z->copie_mode != XPILOT_COPIE_PRETE || vue == z->copie_ordre) return;
	vue = z->copie_ordre;
	const uint32_t debut = z->copie_premiere * 1280 * 128, n = MOT(z->copie_adresse);
	int bonne = z->copie_adresse == (uint32_t)s_pris && z->copie_octets == s_pris_octets && n && n <= s_dessinee;
	for (uint32_t k = 0; k < z->copie_octets; k += 4) bonne &= MOT(z->copie_adresse + k) == (k % 4096 ? (debut + k) / 4 * 0x9E3779B1u : n);
	DIRE("copie %u octets=%u premiere=%u %s", vue, z->copie_octets, z->copie_premiere, bonne ? "bonne" : "MELANGEE");
	if (noyau_option("disparait")) { munmap(s_pris, s_pris_octets); s_rendue = s_pris; s_pris = 0; }
}

uint32_t MmQueryAddressProtect(uint32_t a) { if (a >= 0xA0000000) return noyau_option("cache") ? 4 : 0x404; return noyau_option("droits") && a == ADRESSE_RELAIS ? 2 : 0x20; }
static void poser_xam(void)
{
	static const uint32_t PAGES[] = { 0x816D8000, 0x816E0000, 0x816F1000, 0x8172D000, 0x81A72000, 0x81A73000, 0x81A7C000, 0x81AAC000, 0x82000000 };
	for (unsigned i = 0; i < sizeof PAGES / 4; i++)
		if (mmap((void *)PAGES[i], 4096, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0) != (void *)PAGES[i]) MAL("page");
	memcpy((void *)ADRESSE_LIRE_MANETTE, LIRE_MANETTE, sizeof LIRE_MANETTE);
	for (uint32_t n = 14; n < 32; n++) {
		const uint32_t place = (uint32_t)-(8 * (33 - (int)n)) + 4;
		MOT(0x8172D390 + 4 * (n - 14)) = 0x90010000 | n << 21 | (place & 0xFFFF);
		MOT(0x8172D3E0 + 4 * (n - 14)) = 0x80010000 | n << 21 | (place & 0xFFFF);
	}
	MOT(0x8172D390 + 72) = 0x9181FFF8; MOT(0x8172D390 + 76) = 0x4E800020;
	MOT(0x8172D3E0 + 72) = 0x8181FFF8; MOT(0x8172D3E0 + 76) = 0x7D8803A6; MOT(0x8172D3E0 + 80) = 0x4E800020;
	sauter(0x816D8A58, xam_joueur); sauter(0x81A73044, vraie_manette); sauter(0x81A72884, xam_un); sauter(0x816E0CD8, xam_un);
	/* le jeu appelle depuis son adresse a lui : mflr, stwu, stw, bl, lwz, addi, mtlr, blr */
	static const uint32_t APPEL[] = { 0x7C0802A6, 0x9421FFE0, 0x90010024, 0, 0x80010024, 0x38210020, 0x7C0803A6, 0x4E800020 };
	memcpy((void *)APPEL_DU_JEU, APPEL, sizeof APPEL);
	MOT(APPEL_DU_JEU + 12) = 0x48000001 | ((ADRESSE_LIRE_MANETTE - APPEL_DU_JEU - 12) & 0x03FFFFFC);
	MOT(AUTRE) = LIRE_MANETTE[0]; MOT(AUTRE + 4) = 0x48000000 | ((ADRESSE_LIRE_MANETTE - AUTRE) & 0x03FFFFFC);
	if (noyau_option("plein")) MOT(ADRESSE_RELAIS + 100) = 1;
	struct sigaction s = { .sa_sigaction = instruction, .sa_flags = SA_SIGINFO | SA_NODEFER }; sigaction(SIGILL, &s, 0);
	const char *e = noyau_option("suite");
	for (int i = 0; e && i < XPILOT_PAS; i++) {
		unsigned ms, b; int lx;
		if (sscanf(e, "%u/%x/%d", &ms, &b, &lx) != 3) MAL("suite");
		xpilot_zone.pas[i].ms = ms; xpilot_zone.pas[i].boutons = (uint16_t)b; xpilot_zone.pas[i].sticks[0] = (int16_t)lx;
		e += strcspn(e, ";,"); if (*e++ != ';') break;
	}
}

/* Ce que le jeu voit, a chaque changement : « vu <seconde> <resultat> <boutons> <lx> ». */
static void lire_manette(void)
{
	static INPUT_STATE avant; static uint32_t r_avant;
	INPUT_STATE e; memset(&e, 0x55, sizeof e);
	const uint32_t r = ((Lire)(noyau_option("interne") ? ADRESSE_LIRE_MANETTE : APPEL_DU_JEU))(0, 0, &e);
	if (r) memset(&e, 0, sizeof e);
	if (r == r_avant && !memcmp(&e.gamepad, &avant.gamepad, sizeof e.gamepad)) return;
	if (avant.packet_number && !r && !r_avant && e.packet_number == avant.packet_number) MAL("paquet");
	DIRE("vu %.3f %u %04X %d", (double)(horloge() - DEPART) / XPILOT_HORLOGE_HZ, r, e.gamepad.buttons, e.gamepad.thumb_lx);
	avant = e; r_avant = r;
}

static void poser_noyau(void)
{
	static const uint32_t PAGES[] = { 0x80071000, 0x80088000, 0x80089000, 0x800BD000, 0x800C8000, 0x8010C000, 0x80170000, 0x80171000, 0x80183000 };
	for (unsigned i = 0; i < sizeof PAGES / 4; i++)
		if (mmap((void *)PAGES[i], 4096, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0) != (void *)PAGES[i]) MAL("page");
	memcpy((void *)DEBUT_NOTIFICATIONS, NOTIFICATIONS, sizeof NOTIFICATIONS);
	memcpy((void *)DEBUT_SWAP, SWAP, sizeof SWAP);
	for (uint32_t n = 14; n < 32; n++) {        /* r14 a r31, 32 bits suffisent ici */
		const uint32_t place = (uint32_t)-(8 * (33 - (int)n)) + 4;
		MOT(SAUVE_14 + 4 * (n - 14)) = 0x90010000 | n << 21 | (place & 0xFFFF);
		MOT(REND_14 + 4 * (n - 14)) = 0x80010000 | n << 21 | (place & 0xFFFF);
	}
	MOT(SAUVE_14 + 72) = 0x9181FFF8; MOT(SAUVE_14 + 76) = 0x4E800020;                                   /* stw r12,-8(r1) ; blr */
	MOT(REND_14 + 72) = 0x8181FFF8; MOT(REND_14 + 76) = 0x7D8803A6; MOT(REND_14 + 80) = 0x4E800020;     /* lwz, mtlr, blr */
	sauter(ADRESSE_VERROU_PRENDRE, verrou_prendre); sauter(ADRESSE_VERROU_RENDRE, verrou_rendre);
	sauter(ADRESSE_REGION_ENTRER, region_entrer); sauter(ADRESSE_REGION_SORTIR, region_sortir);
	MOT(TETE_LISTE) = MOT(TETE_LISTE + 4) = TETE_LISTE;
	MOT(RAPPEL_XAM) = (uint32_t)rappel_xam;
	__builtin___clear_cache((char *)0x800BD000, (char *)0x800BE000);
	pthread_mutexattr_t a; pthread_mutexattr_init(&a); pthread_mutexattr_settype(&a, PTHREAD_MUTEX_RECURSIVE); pthread_mutex_init(&s_verrou, &a);
	for (int i = 0; i < 2; i++) ((void (*)(Fiche *, uint32_t))ADRESSE_INSCRIRE)(&s_voisin[i], 1);
	const char *mot = noyau_option("mot");
	if (mot) MOT(strtoul(mot, 0, 16)) ^= 1;
	if (noyau_option("version")) s_version.build = 17489;
	if (noyau_option("sansjeu")) s_jeu = 0;
	if (noyau_option("xefu")) strcpy(s_nom, "\\Device\\Harddisk0\\Partition2\\Compatibility\\XeFu7.xex");
}

uint8_t MmIsAddressValid(const void *a) { (void)a; if (noyau_option("disparait") && !s_pris && xpilot_zone.copie_ordre && a == (const void *)s_rendue) return 0;
	if (a >= (void *)0xA0000000) return a >= (void *)VUE(0) && a < (void *)VUE(IMAGES_EN_MEMOIRE) && !(noyau_option("trou") && ((uint32_t)a & 0x3FF000) == 0x200000);
	return !noyau_option("memoire"); }
uint32_t XexGetModuleHandle(const char *n, HANDLE *h) { if (!strcmp(n, "xam.xex")) { *h = 8; return 0; } if (strcmp(n, "xboxkrnl.exe")) MAL("module"); *h = 7; return 0; }
NTSTATUS XexGetProcedureAddress(HANDLE h, uint32_t n, void **a)
{
	static const uint32_t T[][2] = { { 0x25B, 0x800C8B90 }, { 0x1B1, 0x800BD7A8 }, { 0x1CD, 0x800BD840 }, { 0x125, 0x80088FA0 },
		{ 0x130, 0x800890F8 }, { 0x5F, 0x800718E0 }, { 0x7D, 0x800718F8 } };
	if (h == 8 && n == 401) { *a = (void *)(0x816F14E8 + (noyau_option("adresse") ? 4 : 0)); return 0; }
	if (h != 7) MAL("noyau");
	for (unsigned i = 0; i < sizeof T / 8; i++)
		if (T[i][0] == n) { *a = (void *)(T[i][1] + (n == 0x125 && noyau_option("adresse") ? 4 : 0)); return 0; }
	MAL("fonction 0x%X", n);
}

static void image(void)
{
	if (noyau_option("portage") && !noyau_option("fils")) dessiner();
	uint32_t place[64], info[37] = { 0 }, fiche[6] = { 0 }, x = 0;
	((void (*)(volatile uint32_t *, const uint32_t *, volatile uint32_t *, void *, uint32_t, uint32_t *, uint32_t *, uint32_t *, uint32_t *,
		uint32_t *))ADRESSE_SWAP)(place, fiche, &x, info, 1, &x, &x, &x, &x, &x);
	__sync_fetch_and_add(&s_swaps, 1); __sync_fetch_and_add(&present.envoyees, 1);
	if (noyau_option("sourd") && s_notre) s_notre->fonction(s_notre, 8, 0);
}

static void *jeu(void *rien)
{
	const double par_s = getenv("IMAGES") ? atof(getenv("IMAGES")) : 60;
	for (uint64_t k = 1;; ) {
		sem_wait(&s_va);
		for (; par_s && k / par_s <= s_image_a; k++)
			if (k / par_s > s_image_de && s_jeu) { s_heure_image = DEPART + (uint64_t)(k * (double)XPILOT_HORLOGE_HZ / par_s); image(); if (!noyau_option("muet")) lire_manette(); }
		sem_post(&s_fini);
	}
	return rien;
}
static void *sans_arret(void *rien) { for (;;) { INPUT_STATE e; s_heure_image = 0; image(); ((Lire)APPEL_DU_JEU)(0, 0, &e); if (e.gamepad.left_trigger) MAL("melange"); } return rien; }

/* Le temps passe : le jeu fait les images de cette duree, puis le fil du greffon repart. */
static void avancer(double s)
{
	s_image_de = s_temps; s_image_a = s_temps + s;
	sem_post(&s_va); sem_wait(&s_fini);
	s_temps += s;
	const char *c = noyau_option("change");
	if (c && !s_change && s_temps >= atof(c)) { s_change = 1; strcpy(s_nom, "\\Device\\Harddisk0\\Partition1\\Apps\\Omni360\\Omni360.xex"); }
	regarder_copie();
	static int autre;
	if (noyau_option("autre") && s_temps >= 22 && !autre++) MOT(ADRESSE_LIRE_MANETTE) = DETOUR_AUTRE, __builtin___clear_cache((char *)ADRESSE_LIRE_MANETTE, (char *)ADRESSE_LIRE_MANETTE + 4);
	static unsigned faits;
	unsigned i = 0;
	const char *o = getenv("NOYAU");
	while (o && (o = strstr(o, "ordre="))) {
		unsigned ordre, duree; double quand;
		if (sscanf(o, "ordre=%u:%u:%lf", &ordre, &duree, &quand) == 3 && i++ == faits && s_temps >= quand) {
			faits++;
			xpilot_zone.ordre = ordre; xpilot_zone.ordre_inverse = ~ordre; xpilot_zone.ordre_duree_s = duree; xpilot_zone.ordre_duree_inverse = ~duree;
			xpilot_zone.ordre_numero = (uint8_t)faits;
		}
		o += 6;
	}
}

/* A la coupure : la liste du noyau est-elle comme au depart, et qui a ete prevenu ? */
static void bilan(void)
{
	const uint32_t a = (uint32_t)&s_voisin[0].suivant, b = (uint32_t)&s_voisin[1].suivant;
	const int saine = MOT(TETE_LISTE) == a && MOT(a) == b && MOT(b) == TETE_LISTE && MOT(TETE_LISTE + 4) == b && MOT(b + 4) == a && MOT(a + 4) == TETE_LISTE;
	const volatile XpilotZone *z = &xpilot_zone;
	DIRE("bilan liste=%d jeu=%u xam=%u voisins=%u images=%u fin=%u mode=%u resultat=%u detail=%08X fait=%u lignes=%u autres=%u tour=%u retards=%u ecart=%u duree=%llu entree=%d mmode=%u mfin=%u etapes=%u lectures=%u ajouts=%u absentes=%u guide=%u cmode=%u cfin=%u pris=%d rendus=%u", saine,
		s_swaps, s_xam, s_voisins, z->images, z->fin, z->mode, z->resultat, z->detail[0], z->ordre_fait, z->lignes, z->autres, z->tour_max, z->retards, z->ecart_max,
		(unsigned long long)(z->derniere - z->premiere), MOT(ADRESSE_LIRE_MANETTE) == LIRE_MANETTE[0],
		z->manette_mode, z->manette_fin, z->manette_etape, z->lectures, z->ajouts, z->absentes, z->guide, z->copie_mode, z->copie_fin, s_pris != 0, s_rendus);
}

static void xbdm(int port)
{
	int l = socket(AF_INET, SOCK_STREAM, 0), un = 1;
	struct sockaddr_in a = { .sin_family = AF_INET, .sin_port = htons(port), .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
	setsockopt(l, SOL_SOCKET, SO_REUSEADDR, &un, sizeof un);
	if (bind(l, (void *)&a, sizeof a) || listen(l, 4)) MAL("port");
	for (;;) {
		char q[600]; unsigned at, n;
		FILE *f = fdopen(accept(l, 0, 0), "r+");
		setvbuf(f, 0, _IONBF, 0); fputs("201- connected\r\n", f);
		while (fgets(q, sizeof q, f)) {
			if (sscanf(q, "getmemex addr=0x%x length=0x%x", &at, &n) == 2) {
				fputs("203- binary response follows\r\n", f);
				while (n > 0x4000) { fputc(0, f); fputc(0x40, f); fwrite((void *)at, 1, 0x4000, f); at += 0x4000; n -= 0x4000; }
				fputc(n & 255, f); fputc(n >> 8 | 128, f); fwrite((void *)at, 1, n, f);
			} else if (!strncmp(q, "xbeinfo", 7)) { fprintf(f, "202- x\r\nname=\"%s\"\r\n.\r\n", noyau_option("bord") ? "\\Omni360\\Omni360.xex" : "jeu.xex");
			} else if (!strncmp(q, "screenshot", 10)) {       /* comme Driver 2 */
				fputs("203- b\r\npitch=0xa00 width=0x280 height=0x1e0 format=0x18280186 framebuffersize=0x140000\r\n", f); fwrite((void *)VUE(0), 1, 0x140000, f);
			} else if (sscanf(q, "setmem addr=0x%x data=%n", &at, (int *)&n) == 1) {
				const char *h = q + n; unsigned o, k = 0; const unsigned zone = (unsigned)&xpilot_zone;
				for (; sscanf(h, "%2x", &o) == 1; h += 2, k++) {
					if ((at + k < zone + 36 || at + k > zone + 52) && (at + k < zone + 9328 || at + k >= zone + 9840)) MAL("ecriture hors de l'ordre : 0x%08X", at + k);
					((volatile uint8_t *)at)[k] = (uint8_t)o;
				}
				fprintf(f, "200- set %u bytes\r\n", k);
			} else if (!strncmp(q, "modules", 7)) {
				fprintf(f, "202- m\r\nname=\"xboxkrnl.exe\" base=0x80040000 size=0x001b0000 check=0x0\r\nname=\"jeu.xex\" base=0x82000000 size=0x00100000 check=0x0\r\n.\r\n");
			} else if (!strncmp(q, "bye", 3)) { fputs("200- bye\r\n", f); break; }
			else MAL("ordre XBDM imprevu : %s", q);
		}
		fclose(f);
	}
}

int main(int c, char **v)
{
	if (c < 5) return 2;
	s_dossier = v[2]; s_vitesse = atof(v[3]); s_arret = atof(v[4]);
	if (c > 5) s_panne = v[5];
	pthread_t t;
	poser_xam(); poser_portage(); poser_noyau(); sem_init(&s_va, 0, 0); sem_init(&s_fini, 0, 0); pthread_create(&t, 0, jeu, 0);
	if (noyau_option("fils")) { pthread_create(&t, 0, sans_arret, 0); pthread_create(&t, 0, sans_arret, 0); }
	uint32_t r = xsdk_plugin_entry(0x1234, 1, 0);
	DIRE("entree %u", r);
	if (!r) return 4;
	if (atoi(v[1])) xbdm(atoi(v[1]));
	for (;;) pause();
}
