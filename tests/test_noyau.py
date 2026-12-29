"""test_noyau.py <objdump> : outils/noyau.py sur un faux noyau. Le vrai code n'est connu qu'apres l'essai 1."""
import os, struct, subprocess, sys
ICI = os.path.dirname(os.path.abspath(__file__))
OUTIL = os.path.join(ICI, "..", "outils", "noyau.py")
sys.path[:0] = [os.path.join(ICI, "..", "outils"), os.path.join(ICI, "..", "pc")]
import entete_noyau, noyau, xpilot
from outils_test import lancer
NOP, BLR, SWAP, APPEL = 0x60000000, 0x4E800020, noyau.SWAP, noyau.APPEL
bl = lambda de, vers, lien=1: 0x48000000 | (vers - de) & 0x03FFFFFC | lien
OU = SWAP + 0x140


def faux(**autres):
    """les plages de xpilot.py, remplies de nop ; autres : {adresse: mot}"""
    m = {a: NOP for debut, taille in xpilot.PLAGES for a in range(debut, debut + taille, 4)}
    m.update({SWAP + 4 * i: v for i, v in enumerate(noyau.DEBUT_SWAP)})
    m.update({OU - 8: 0x38600008, OU - 4: 0x38800000, OU: bl(OU, APPEL), OU + 16: BLR})
    m.update(autres.get("mots", {}))
    return m

def mauvais(m): return [t for bon, t in noyau.analyser(m) if not bon]


def t_conforme(d, port): assert mauvais(faux()) == [] and noyau.previent(faux()) == [OU]

def t_parametre_loin(d, port):      # vrai noyau : « li r3,8 » est 9 instructions avant l'appel
    assert noyau.previent(faux(mots={OU - 8: NOP, OU - 36: 0x38600008})) == [OU]

def t_sauts(d, port):
    assert noyau.saut(SWAP + 4, 0x48044021) == (0x8010CBB4, True) and noyau.saut(0x80001000, bl(0x80001000, 0x80000F00, 0)) == (0x80000F00, False)
    assert noyau.saut(0, NOP) is None

def t_differences(d, port):
    loin = {0: 0x3D609144, 4: 0x616B0000, 8: 0x7D6903A6, 12: 0x4E800420}       # lis, ori, mtctr, bctr
    for mots, texte in (
            ({SWAP + 12: NOP}, "debut de VdSwap"), ({SWAP + k: v for k, v in loin.items()}, "VdSwap : deja"), ({SWAP: bl(SWAP, 0x80163000, 0)}, "VdSwap : deja"),
            ({0x800BD840 + k: v for k, v in loin.items()}, "VdRegisterGraphicsNotification : deja"), ({APPEL: bl(APPEL, 0x80163000, 0)}, "Routines : deja"),
            ({OU - 8: 0x38600007}, "pas trouve"), ({OU - 4: 0x38600001}, "pas trouve"), ({OU: NOP}, "pas trouve"), ({OU: bl(OU, APPEL + 4)}, "pas trouve"),
            ({OU - 4: bl(OU - 4, 0x80100000)}, "pas trouve"), ({SWAP + 0x20: BLR}, "pas trouve"),       # apres la fin de VdSwap
            ({OU + 4: 0x38600008, OU + 8: bl(OU + 8, APPEL)}, "evenement 8")):                          # deux fois
        assert any(texte in t for t in mauvais(faux(mots=mots))), (texte, mauvais(faux(mots=mots)))

def t_plage_absente(d, port): assert any("absente" in t for t in mauvais({a: m for a, m in faux().items() if a >= SWAP}))

def t_appel_final(d, port): assert noyau.previent(faux(mots={OU: bl(OU, APPEL, 0)})) == [OU]     # b au lieu de bl

def outil(d): return subprocess.run([sys.executable, OUTIL, d, "--objdump", sys.argv[1]], capture_output=True, text=True)

def t_outil(d, port):
    m = faux()
    for debut, taille in xpilot.PLAGES:
        open(f"{d}/noyau-{debut:08X}.bin", "wb").write(b"".join(struct.pack(">I", m[a]) for a in range(debut, debut + taille, 4)))
    p = outil(d); assert p.returncode == 0 and "DIFFERENT" not in p.stdout and f"0x{OU:08X} -> 0x{APPEL:08X}" in p.stdout, p
    dis = open(d + "/noyau-800C8A00.dis").read(); assert "800c8b90:\t7d 88 02 a6 \tmflr    r12" in dis, dis[:900]
    with open(d + "/noyau-800C8A00.bin", "r+b") as f: f.seek(0x190); f.write(bytes(4))
    p = outil(d); assert p.returncode == 1 and "DIFFERENT" in p.stdout, p

def t_entete(d, port):       # fabrique depuis des copies ; refuse ce qui manque ou differe
    import hashlib
    b = bytes(range(64)); open(d + "/noyau-80001000.bin", "wb").write(bytes(16) + b); T = [("X", "noyau", 0x80001010, 16, hashlib.sha256(b).hexdigest())]
    t = entete_noyau.fabriquer([d], T); assert "X[] = {\n\t0x00010203, 0x04050607" in t and t.count("0x") == 11 + 16 and t.endswith("#endif\n"), t
    for faux, texte in (([("X", "noyau", 0x80001014, 16, "")], "absente"), ([("X", "xam", 0x80001010, 16, "")], "absente"), ([("X", "noyau", 0x80001000, 16, T[0][4])], "inattendues")):
        try: entete_noyau.fabriquer([d], faux); raise AssertionError(texte)
        except ValueError as e: assert texte in str(e), e

def t_vide(d, port): p = outil(d); assert p.returncode == 1 and "ARRET" in p.stderr, p


lancer(dict(globals()), 0)
