#!/usr/bin/env python3
"""Fabrique greffon/noyau17559.h depuis les copies de sa propre console. Ne contacte pas la console.

entete_noyau.py <dossier de « xpilot.py noyau »> <dossier de « xpilot.py systeme »> [sortie]

Le greffon compare ces instructions a celles de la console avant d'agir. Elles viennent du systeme de Microsoft : ce fichier
ne se publie pas. Refuse si les copies ne sont pas celles du noyau 17559 sans detournement (empreintes SHA-256 ci-dessous).
"""
import glob, hashlib, os, re, struct, sys

# nom, module, adresse, nombre d'instructions, empreinte
TABLES = (
    ("NOTIFICATIONS", "noyau", 0x800BD798, 100,
     "5448b73da82848d7ebcc48e24720e068b463fe961d50ec7cc4b4708fec426a51"),
    ("SWAP", "noyau", 0x800C8B90, 95,
     "ff761612fa7b096752cde9bd51803bf0d7e8eca804547f041b378f727291d16f"),
    ("LIRE_MANETTE", "xam", 0x816F14E8, 117,
     "218d2b2479d523401f38d90586d24013dca12b3540ea298dcea691c2f2681785"),
)
ENTETE = """#ifndef NOYAU17559_H
#define NOYAU17559_H

#include <stdint.h>

// Fabrique par outils/entete_noyau.py depuis sa propre console, systeme 2.0.17559.0. Le greffon refuse d'agir si ces
// instructions different. Ne pas publier : elles viennent du systeme de Microsoft.

enum {
	ADRESSE_PREVENIR = 0x800BD7A8, // VdCallGraphicsNotificationRoutines
	ADRESSE_INSCRIRE = 0x800BD840, // VdRegisterGraphicsNotification
	ADRESSE_SWAP = 0x800C8B90,     // VdSwap
	// Le verrou et la region qui encadrent l'ajout, le retrait et les appels.
	ADRESSE_VERROU_PRENDRE = 0x80088FA0,
	ADRESSE_VERROU_RENDRE = 0x800890F8,
	ADRESSE_REGION_ENTRER = 0x800718E0,
	ADRESSE_REGION_SORTIR = 0x800718F8,

	DEBUT_NOTIFICATIONS = 0x800BD798,
	DEBUT_SWAP = 0x800C8B90,
};

// XamInputGetState (xam 401), et une place libre de sa section de code, a portee d'un saut simple.
enum { ADRESSE_LIRE_MANETTE = 0x816F14E8, ADRESSE_RELAIS = 0x81A7C000 };
"""


def lire(dossiers, module, adresse, nombre):
    """les octets, pris dans les copies <module>-<adresse>.bin ; None s'ils n'y sont pas"""
    for dossier in dossiers:
        for f in glob.glob(os.path.join(dossier, module + "-*.bin")):
            debut = int(re.search(r"-([0-9A-F]{8})\.bin$", f)[1], 16)
            ou = adresse - debut
            if 0 <= ou <= os.path.getsize(f) - 4 * nombre:
                with open(f, "rb") as g:
                    g.seek(ou)
                    return g.read(4 * nombre)


def fabriquer(dossiers, tables=TABLES):
    texte = ENTETE
    for nom, module, adresse, nombre, empreinte in tables:
        d = lire(dossiers, module, adresse, nombre)
        if d is None:
            raise ValueError(f"{nom} : 0x{adresse:08X} absente des copies")
        if hashlib.sha256(d).hexdigest() != empreinte:
            raise ValueError(f"{nom} : instructions inattendues. Autre version du systeme, ou fonction deja detournee")
        mots = [f"0x{m:08X}" for m, in struct.iter_unpack(">I", d)]
        texte += f"\nstatic const uint32_t {nom}[] = {{\n"
        texte += "".join("\t" + ", ".join(mots[i:i + 8]) + ",\n" for i in range(0, nombre, 8)) + "};\n"
    return texte + "\n#endif\n"


def main():
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    sortie = sys.argv[3] if len(sys.argv) == 4 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "greffon", "noyau17559.h")
    try:
        texte = fabriquer(sys.argv[1:3])
    except ValueError as e:
        sys.exit(f"ARRET : {e}")
    with open(sortie, "w") as f:
        f.write(texte)
    print("ecrit :", sortie)


if __name__ == "__main__":
    main()
