#!/usr/bin/env python3
"""Analyse sur PC le code du noyau copie par « xpilot.py noyau ». Ne contacte pas la console.

noyau.py <dossier> [--objdump <objdump PowerPC>]

Ecrit noyau-*.dis a cote des copies, verifie ce qui peut l'etre et liste les appels. Code de sortie 0 si tout est
conforme. La forme de la fiche, le verrou et le retrait restent a lire dans le .dis.
"""
import argparse, glob, os, re, struct, subprocess, sys

OBJDUMP = os.environ.get("OBJDUMP", "powerpc-xsdk-elf-objdump")
# Adresses du noyau 17559 (xSDK, results/2026-10-10-probe-exports) : lues, pas encore verifiees sur notre console.
FONCTIONS = {0x800BD798: "VdRegisterXamGraphicsNotification", 0x800BD7A8: "VdCallGraphicsNotificationRoutines",
             0x800BD840: "VdRegisterGraphicsNotification", 0x800C8B90: "VdSwap"}
APPEL, SWAP = 0x800BD7A8, 0x800C8B90
FIN_SWAP = 0x800C8E00       # fin de la copie ; la recherche s'arrete avant, au retour de VdSwap
# Quatre premieres instructions de VdSwap, constatees par AnyLink360 sur ce noyau.
DEBUT_SWAP = (0x7D8802A6, 0x48044021, 0x9421FF40, 0x3D608017)
LI_R3_8 = 0x38600008
RETOURS = (0x4E800020, 0x4E800420)     # blr, bctr


def charger(dossier):
    """{adresse: instruction}"""
    mots = {}
    for f in sorted(glob.glob(os.path.join(dossier, "noyau-*.bin"))):
        debut, d = int(re.search(r"noyau-([0-9A-F]{8})\.bin$", f)[1], 16), open(f, "rb").read()
        mots.update((debut + 4 * i, m) for i, (m,) in enumerate(struct.iter_unpack(">I", d)))
    return mots


def saut(adresse, mot):
    """(destination, appel) d'un b ou bl, sinon None"""
    if mot >> 26 != 18:
        return None
    ecart = (mot & 0x03FFFFFC) - ((mot & 0x02000000) << 1)
    return ((0 if mot & 2 else adresse) + ecart) & 0xFFFFFFFF, bool(mot & 1)


def accroche(mots, a):
    """le debut de la fonction part-il ailleurs tout de suite, comme un accrochage ? (b, ou lis + ori/addi/lwz + mtctr + bctr)"""
    m = [mots.get(a + 4 * i, 0) for i in range(4)]
    return bool(m[0] >> 26 == 18 or (m[0] & 0xFC1F0000 == 0x3C000000 and m[2] & 0xFC1FFFFF == 0x7C0903A6 and m[3] == 0x4E800420))


def previent(mots):
    """adresses, dans VdSwap, des appels a VdCallGraphicsNotificationRoutines avec 8 comme premier parametre"""
    out, a = [], SWAP
    while a < FIN_SWAP and a in mots:
        s = saut(a, mots[a])
        if s and s[0] == APPEL:
            for b in range(a - 4, max(a - 68, SWAP - 4), -4):
                if mots[b] == LI_R3_8:
                    out.append(a)
                if mots[b] & 0xFFE00000 == 0x38600000 or mots[b] >> 26 in (16, 18, 19):
                    break       # r3 a recu autre chose, ou un autre chemin arrive ici
        if mots[a] in RETOURS or (s and not s[1] and not SWAP <= s[0] < FIN_SWAP):
            break               # fin de VdSwap
        a += 4
    return out


def analyser(mots):
    """[(conforme, texte)]"""
    r = []
    for a, nom in FONCTIONS.items():
        if any(a + 4 * i not in mots for i in range(4)):
            r.append((False, f"{nom} : absente de la copie"))
        elif a != 0x800BD798:   # celle-ci est trop courte pour en juger
            r.append((not accroche(mots, a), f"{nom} : " + ("deja accrochee ?" if accroche(mots, a) else "pas de saut au debut")))
    vu = tuple(mots.get(SWAP + 4 * i, 0) for i in range(4))
    r.append((vu == DEBUT_SWAP, "debut de VdSwap : " + " ".join(f"{m:08X}" for m in vu)))
    ou = previent(mots)
    r.append((len(ou) == 1, "VdSwap previent avec l'evenement 8 : " + (", ".join(f"0x{a:08X}" for a in ou) or "pas trouve")))
    return r


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dossier"); p.add_argument("--objdump", default=OBJDUMP)
    a = p.parse_args()
    mots = charger(a.dossier)
    if not mots:
        sys.exit(f"ARRET : pas de noyau-*.bin dans {a.dossier}")
    for f in sorted(glob.glob(os.path.join(a.dossier, "noyau-*.bin"))):
        texte = subprocess.run([a.objdump, "-D", "-b", "binary", "-m", "powerpc", "-M", "cell", "-EB",
                                "--adjust-vma=0x" + f[-12:-4], f], check=True, capture_output=True, text=True).stdout
        with open(f[:-4] + ".dis", "w") as g:
            g.write(texte)
        print("desassemble :", f[:-4] + ".dis")
    resultats = analyser(mots)
    for bon, texte in resultats:
        print("conforme  " if bon else "DIFFERENT ", texte)
    for x, m in sorted(mots.items()):
        s = saut(x, m)
        if s and s[1]:
            print(f"appel       0x{x:08X} -> 0x{s[0]:08X}", FONCTIONS.get(s[0], ""))
    sys.exit(0 if all(b for b, _ in resultats) else 1)


if __name__ == "__main__":
    main()
