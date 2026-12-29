"""test_manette.py : la copie du systeme et son analyse, sur de faux modules. Le vrai XAM n'est connu qu'apres l'essai M1."""
import os, socket, struct, sys, threading
ICI = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(ICI, "..", "outils"), os.path.join(ICI, "..", "pc")]
import image, manette, xpilot
from xbdm import Refused
from outils_test import lancer
XAM, NOYAU, MFLR = 0x815F0000, 0x80040000, 0x7D8802A6
LOIN = (0x3D6081E6, 0x616B1234, 0x7D6903A6, 0x4E800420)


def refuse(f, erreur, texte=""):
    try: f()
    except erreur as e: assert texte in str(e), repr(e)
    else: raise AssertionError("aucune erreur")


def module(base, taille, exports, mots=(), vide=None):
    """une image : en-tete, .edata avec la liste, .text plein de nop, .data inscriptible"""
    d = bytearray(b"\x60\0\0\0" * (taille // 4)); d[:0x1000] = bytes(0x1000)
    d[:2] = b"MZ"; struct.pack_into("<I", d, 0x3C, 0x80); d[0x80:0x84] = b"PE\0\0"; struct.pack_into("<H", d, 0x86, 3); struct.pack_into("<H", d, 0x94, 0xE0)
    for i, (nom, ou, long, droits) in enumerate(((b".edata", 0x1000, 0x3000, 0x40000000), (b".text", 0x4000, taille - 0x5000, 0x60000020), (b".data", taille - 0x1000, 0x1000, 0xC0000000))):
        o = 0x80 + 24 + 0xE0 + 40 * i; struct.pack_into("<8sII", d, o, nom, long, ou); struct.pack_into("<I", d, o + 36, droits)
    n = max(exports)
    d[0x1000:0x100C + 4 * n] = struct.pack(">3I", base >> 16, n, 1) + b"".join(struct.pack(">I", exports[k] - base if k in exports else 0) for k in range(1, n + 1))
    for a, v in dict(mots).items(): struct.pack_into(">I", d, a - base, v)
    if vide: d[vide[0] - base:vide[0] - base + vide[1]] = bytes(vide[1])
    return bytes(d)

E_XAM = {401: XAM + 0x5000, 402: XAM + 0x5100, 408: XAM + 0x5200, 685: XAM + 0x5300}
E_NOYAU = {**manette.TEMOINS, 486: NOYAU + 0x5000}
def xam(mots=(), vide=(XAM + 0x30000, 256)): return module(XAM, 0x40000, E_XAM, {**{a: MFLR for a in E_XAM.values()}, **dict(mots)}, vide)
def noyau(exports=E_NOYAU): return module(NOYAU, 0xA0000, exports)


class Console:
    """modules et memoire ; illisibles : adresses refusees ; muette : silence apres ce nombre d'ordres"""
    def __init__(self, port, images, illisibles=(), muette=None, titre=rb"\Omni360\Omni360.xex"):
        self.s = socket.create_server(("127.0.0.1", port)); self.ordres = []; a = (images, illisibles, muette, titre)
        threading.Thread(target=self.servir, args=a, daemon=True).start()
    def servir(self, images, illisibles, muette, titre):
        c, _ = self.s.accept(); f = c.makefile("rb"); c.sendall(b"201- connected\r\n")
        for q in f:
            q = q.decode().strip(); self.ordres.append(q)
            if muette and len(self.ordres) >= muette: continue
            if q.startswith("xbeinfo"): r = b'202- m\r\nname="' + titre + b'"\r\n.\r\n'
            elif q == "modules": r = b"202- m\r\n" + b"".join(b'name="%s" base=0x%08x size=0x%08x check=0x0\r\n' % (n, b, len(d)) for n, b, d in images) + b".\r\n"
            elif q.startswith("getmemex"):
                a, n = (int(v.split("=")[1], 16) for v in q.split()[1:]); r = b"203- b\r\n"
                d = b"" if a in illisibles else next(d[a - b:a - b + n] for _, b, d in images if b <= a < b + len(d))
                m = [d[i:i + 0x7000] for i in range(0, len(d), 0x7000)] or [b""]
                r += b"".join(struct.pack("<H", len(p) | (0x8000 if i == len(m) - 1 else 0)) + p for i, p in enumerate(m))
            else: r = b"200- bye\r\n"
            c.sendall(r)

IMAGES = lambda: [(b"xboxkrnl.exe", NOYAU, noyau()), (b"xam.xex", XAM, xam())]
def lire(port, o, wait=5): return xpilot.systeme("127.0.0.1", o, port, wait, 0)


def t_copie_et_analyse(d, port):
    k = Console(port, IMAGES()); l = lire(port, d + "/s"); k.s.close()
    assert all("0 morceaux" in x for x in l) and {q.split()[0] for q in k.ordres} == {"xbeinfo", "modules", "getmemex", "bye"}, (l, k.ordres)
    assert not any(XAM + 0x3F000 <= int(q.split()[1][5:], 16) < XAM + 0x40000 for q in k.ordres if q.startswith("getmemex"))     # pas les donnees
    assert sum(len(b) for _, b in manette.charger(d + "/s", "xam")) == 0x3F000
    bon, l = manette.analyser(d + "/s"); t = "\n".join(l)
    assert bon and "XamInputGetState : 0x815F5000 7D8802A6" in t and "XInputdReadState : 0x80045000" in t and "place vide : 0x81620000, 256" in t and "DETOURNEE" not in t, t

def t_morceau_illisible(d, port):
    k = Console(port, IMAGES(), illisibles=(XAM + 0x14000,)); l = lire(port, d + "/s"); k.s.close(); assert "1 morceaux" in l[0], l
    m = manette.charger(d + "/s", "xam"); assert manette.mot(m, XAM + 0x14000) is None and manette.mot(m, XAM + 0x24000) == 0x60000000 and manette.analyser(d + "/s")[0]

def t_arrets(d, port):
    for images, kw, texte in (([IMAGES()[0], (b"xam.xex", XAM, xam()[:0x80] + bytes(0x1000))], {}, "non reconnu"), ([(b"xboxkrnl.exe", NOYAU, noyau())], {}, "liste des modules"),
                              (IMAGES(), dict(titre=rb"\jeu\default.xex"), "tableau de bord"), (IMAGES(), dict(illisibles=(XAM,)), "illisible")):
        k = Console(port, images, **kw); refuse(lambda: lire(port, d + "/x"), Refused, texte); k.s.close(); port += 100
        assert k.ordres[-1] == "bye" and sum(q.startswith("getmemex") for q in k.ordres) <= 1, k.ordres
    for n in (1, 2, 3, 6):
        k = Console(port, IMAGES(), muette=n); refuse(lambda: lire(port, f"{d}/{n}", 1), TimeoutError); k.s.close(); port += 100; assert len(k.ordres) == n, k.ordres       # plus rien apres un silence

def t_trop_de_trous(d, port):
    gros = module(XAM, 0x200000, E_XAM); k = Console(port, [(b"xam.xex", XAM, gros), IMAGES()[0]], illisibles=range(XAM + 0x4000, XAM + 0x200000, 0x10000))
    refuse(lambda: lire(port, d + "/s"), Refused, "trop de memoire"); k.s.close()

def analyse(d, x, n=None):
    os.makedirs(d, exist_ok=True); open(f"{d}/xam-{XAM:08X}.bin", "wb").write(x); open(f"{d}/noyau-{NOYAU:08X}.bin", "wb").write(n or noyau())
    bon, l = manette.analyser(d); return bon, "\n".join(l)

def t_pas_possible(d, port):
    a = E_XAM[401]
    for i, (x, n, texte) in enumerate(((xam({a + 4 * i: v for i, v in enumerate(LOIN)}), None, "DETOURNEE vers 0x81E61234"), (xam({a: 0x48000100}), None, "DETOURNEE vers 0x815F5100"),
                              (xam({a: 0x48000101}), None, "PAS POSSIBLE"), (xam({a: 0x4182000C}), None, "PAS POSSIBLE"), (xam(vide=(XAM + 0x30000, 36)), None, "aucune place"),
                              (xam(), noyau({**E_NOYAU, 0x25B: NOYAU + 0x100}), "deja verifiees"), (bytes(0x40000), None, "pas trouvee"),
                              (xam()[:0x3000] + xam()[0x1000:0x2000] + xam()[0x4000:], None, "pas trouvee"))):
        bon, t = analyse(f"{d}/{i}", x, n); assert not bon and texte in t, (i, t)

def t_blue360_vu(d, port):      # lui detourne la 402, pas la 401 : la notre reste possible
    bon, t = analyse(d + "/a", xam({E_XAM[402] + 4 * i: v for i, v in enumerate(LOIN)})); assert bon and "XamInputSetState : 0x815F5100 3D6081E6 616B1234 7D6903A6 4E800420 60000000 60000000 DETOURNEE vers 0x81E61234" in t, t

def t_addi_signe(d, port):
    m = [(0, struct.pack(">4I", 0x3D6081E7, 0x396B9234, 0x7D6903A6, 0x4E800420))]; assert manette.detour(m, 0) == 0x81E69234

def t_portee(d, port):
    m = [(0x80000000, bytes(64)), (0x84000000, bytes(64))]; assert manette.places(m, 0x80000100, [(0x80000000, 0x90000000)]) == [(0x80000000, 64)] and manette.places(m, 0x80000100, []) == []


lancer(dict(globals()), 30000)
