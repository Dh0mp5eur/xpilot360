"""test_xex.py <xex> <elf> <base> <fin> : le controle du .xex accepte le bon et refuse les mauvais."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "outils"))
import struct, subprocess
import verifier_xex as v
from outils_test import lancer
XEX, ELF = open(sys.argv[1], "rb").read(), open(sys.argv[2], "rb").read()
BASE, FIN = int(sys.argv[3], 0), int(sys.argv[4], 0)
CHECK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "xsdk", "tools", "check_plugin.py")


def refuse(texte, xex=XEX, elf=ELF, base=BASE, fin=FIN, **k):
    try: v.verifier(xex, elf, base, fin, **k)
    except v.Mauvais as e: assert texte in str(e), e; return
    raise AssertionError("accepte")

def abime(o, valeur=None):
    b = bytearray(XEX); b[o] = b[o] ^ 1 if valeur is None else valeur; return bytes(b)


def t_bon(d, _):
    r = v.verifier(XEX, ELF, BASE, FIN); assert r["base"] == 0x91440000 and r["fin"] <= 0x91680000 and r["zone"] % 4 == 0

def t_mauvaise_base(d, _): refuse("base", base=BASE + 0x10000)
def t_trop_grand(d, _): refuse("au-dela", fin=BASE + 0x2000)
def t_pas_une_dll(d, _): refuse("type de module", abime(7, 1))
def t_entete_abime(d, _): refuse("en-tete", abime(struct.unpack(">I", XEX[16:20])[0] + 0x17C))
def t_region(d, _): refuse("region", abime(struct.unpack(">I", XEX[16:20])[0] + 0x178))
def t_page_abimee(d, _): refuse("page", abime(len(XEX) - 0x1000))
def t_import_en_trop(d, _): refuse("0x1A2", permis=v.PERMIS - {("xboxkrnl.exe", 0x1A2)})

def t_autre_elf(d, _):
    b = bytearray(ELF); b[ELF.index(b"XPILOT1\0")] ^= 1; refuse("different de l'ELF", elf=bytes(b))

def t_cache_vide(d, _):       # qemu n'a pas de cache : au moins, l'instruction dcbf et le sync qui suit sont la
    mots = struct.unpack(f">{len(ELF) // 4}I", ELF[:len(ELF) // 4 * 4]); ici = [i for i, m in enumerate(mots) if m & 0xFFE007FF == 0x7C0000AC]
    fins = [i for i, k in zip(ici, ici[1:] + [1 << 30]) if k - i > 40]       # une boucle avant de copier, une avant de comparer
    assert len(fins) == 2 and all(0x7C0004AC in mots[i:i + 16] for i in fins), (ici, fins)

def t_flottants_et_vmx(d, _):
    for code, bon in (("7c 08 02 a6 \tmflr    r0", True), ("fc 01 08 2a \tfadd    f0,f1,f1", False), ("c0 03 00 00 \tlfs     f0,0(r3)", False), ("10 00 04 c4 \tvxor    v0,v0,v0", False), ("7c 00 18 ce \tlvx     v0,0,r3", False)):
        p = subprocess.run([sys.executable, CHECK], input=f"91442000 <f>:\n91442000:\t{code}\n", capture_output=True, text=True)
        assert (p.returncode == 0) == bon, (code, p)


lancer(dict(globals()), 0)
