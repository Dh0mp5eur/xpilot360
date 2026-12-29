#!/usr/bin/env python3
"""Analyse sur PC les copies de XAM et du noyau faites par « xpilot.py systeme ». Ne contacte pas la console.

manette.py <dossier>

Trouve les fonctions de la manette par la liste des fonctions de chaque module, dit lesquelles sont deja detournees, et
cherche dans XAM une place vide pour un relais (NOTES.md). Code de sortie 0 si le detournement parait possible.
"""
import glob, os, re, struct, sys
from noyau import saut
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import image
from xbdm import Refused

MANETTE = (("xam", 401, "XamInputGetState"), ("xam", 402, "XamInputSetState"), ("xam", 408, "XamInputGetKeystrokeEx"),
           ("xam", 685, "XamInputGetCapabilitiesEx"), ("noyau", 486, "XInputdReadState"))
# Verifie sur cette console aux essais 1 et 3 : prouve que la liste est bien lue.
TEMOINS = {0x25B: 0x800C8B90, 0x1B1: 0x800BD7A8, 0x1CD: 0x800BD840}
PORTEE, RELAIS, EXECUTION = 0x02000000, 24, 0x20000000


def charger(dossier, module):
    """[(adresse, octets)]"""
    return [(int(re.search(r"-([0-9A-F]{8})\.bin$", f)[1], 16), open(f, "rb").read())
            for f in sorted(glob.glob(os.path.join(dossier, module + "-*.bin")))]


def mot(morceaux, a):
    for debut, d in morceaux:
        if debut <= a <= debut + len(d) - 4:
            return struct.unpack_from(">I", d, a - debut)[0]


def liste(morceaux):
    """(debut, fin, {numero: adresse}) de la liste des fonctions, ou None"""
    trouvees = _listes(morceaux)
    return trouvees[0] if len(trouvees) == 1 else None


def fonctions(morceaux):
    l = liste(morceaux)
    return l[2] if l else {}


def _listes(morceaux):
    """Forme vue sur la console le 29/12/2026, dans le noyau et dans XAM, en gros-boutiste : adresse du
    module / 65536, nombre, premier numero (1), puis un decalage par fonction. La marque qui precede est effacee."""
    if not morceaux:
        return []
    base = morceaux[0][0]
    listes = []
    for ou, d in morceaux:
        for r in re.finditer(re.escape(struct.pack(">I", base >> 16)), d):
            i = r.start()
            if i % 4 or i + 12 > len(d):
                continue
            nombre, premier = struct.unpack_from(">2I", d, i + 4)
            if premier == 1 and 100 < nombre < 20000 and i + 12 + 4 * nombre <= len(d):
                listes.append((ou + i - 32, ou + i + 12 + 4 * nombre, {premier + k: base + v & 0xFFFFFFFF for k, v in enumerate(struct.unpack_from(f">{nombre}I", d, i + 12)) if v}))
    return listes


def detour(morceaux, a):
    """ou mene un detournement pose au debut de la fonction, sinon None"""
    m = [mot(morceaux, a + 4 * i) or 0 for i in range(4)]
    s = saut(a, m[0])
    if s and not s[1]:
        return s[0]
    if m[0] & 0xFC1F0000 == 0x3C000000 and m[2] & 0xFC1FFFFF == 0x7C0903A6 and m[3] == 0x4E800420:
        bas = m[1] & 0xFFFF
        if m[1] >> 26 == 14:        # addi : signe
            bas -= (bas & 0x8000) << 1
        return ((m[0] & 0xFFFF) << 16) + bas & 0xFFFFFFFF


def deplacable(m):
    """cette instruction fait-elle la meme chose ailleurs ? (ni saut, ni appel systeme, ni vide)"""
    return m not in (None, 0) and m >> 26 not in (16, 17, 18, 19)


def code(morceaux):
    """[(debut, fin)] des sections executables, d'apres l'en-tete du module"""
    try:
        return [(morceaux[0][0] + ou, morceaux[0][0] + ou + long) for _, ou, long, droits in image.sections(morceaux[0][1], 1 << 32) if droits & EXECUTION]
    except (IndexError, Refused):
        return []


def places(morceaux, a, executables, interdit=(0, 0), taille=RELAIS):
    """[(adresse, longueur)] : dans le code, hors de la liste des fonctions, dont les cases vides sont aussi des zeros : suites de zeros alignees, a portee d'un saut depuis a, les plus longues d'abord"""
    out = []
    for debut, d in morceaux:
        for r in re.finditer(rb"\0{%d,}" % (taille + 16), d):
            ou = debut + r.start() + 15 & ~15       # une marge : les premiers zeros peuvent appartenir a ce qui precede
            long = debut + r.end() - ou & ~3
            if ou < interdit[1] and interdit[0] < ou + long:
                continue
            if long >= taille and abs(ou - a) < PORTEE - 64 and any(x <= ou and ou + long <= y for x, y in executables):
                out.append((ou, long))
    return sorted(out, key=lambda p: -p[1])


def analyser(dossier):
    """(possible, lignes)"""
    modules = {m: charger(dossier, m) for m in ("xam", "noyau")}
    listes = {m: fonctions(v) for m, v in modules.items()}
    lignes = [f"{m} : {sum(len(d) for _, d in v)} octets, {len(listes[m])} fonctions" for m, v in modules.items()]
    if any(listes["noyau"].get(n) != a for n, a in TEMOINS.items()):
        return False, lignes + ["DIFFERENT : la liste du noyau ne donne pas les adresses deja verifiees"]
    for m, n, nom in MANETTE:
        a = listes[m].get(n)
        if a is None or mot(modules[m], a) is None:
            lignes.append(f"{nom} : pas trouvee")
            continue
        vers = detour(modules[m], a)
        lignes.append(f"{nom} : 0x{a:08X} " + " ".join(f"{mot(modules[m], a + 4 * i) or 0:08X}" for i in range(6)) + (f" DETOURNEE vers 0x{vers:08X}" if vers else ""))
    a = listes["xam"].get(401)
    if a is None or mot(modules["xam"], a) is None:
        return False, lignes
    libres = places(modules["xam"], a, code(modules["xam"]), liste(modules["xam"])[:2])
    lignes += [f"place vide : 0x{ou:08X}, {long} octets" for ou, long in libres[:8]] or ["aucune place vide a portee"]
    bon = detour(modules["xam"], a) is None and deplacable(mot(modules["xam"], a)) and bool(libres)
    return bon, lignes + ["detournement par un seul mot : " + ("parait possible" if bon else "PAS POSSIBLE tel quel")]


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    bon, lignes = analyser(sys.argv[1])
    print("\n".join(lignes))
    sys.exit(0 if bon else 1)


if __name__ == "__main__":
    main()
