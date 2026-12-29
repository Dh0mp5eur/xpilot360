"""test_xpilot.py <guest> : xpilot.py contre le vrai greffon (faux noyau, faux XBDM), puis contre des consoles en panne."""
import os, socket, struct, subprocess, sys, threading, time, zlib
ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ICI, "..", "pc"))
import ecran, pad, xpilot, zone as zones
from outils_test import lancer
from xbdm import Refused, Xbdm, symbol
GUEST = os.path.abspath(sys.argv[1])


class Greffon:
    def __init__(self, port, d, vitesse, panne="", **env):
        self.p = subprocess.Popen(["qemu-ppc", GUEST, str(port), d, str(vitesse), "0", panne], stdout=subprocess.DEVNULL, env={**os.environ, **env})
    def __enter__(self): time.sleep(.5); return self
    def __exit__(self, *_):
        vivant = self.p.poll() is None; self.p.kill(); self.p.wait()
        assert vivant, "le greffon s'est arrete"

def etat(port, **k):
    adresse, avant, apres = xpilot.etat("127.0.0.1", GUEST, port, **{"wait": 5, "ecart": .5, **k})
    return *xpilot.compte_rendu(adresse, avant, apres), avant, apres

def refuse(f, erreur, texte=""):
    try: f()
    except erreur as e: assert texte in str(e), e; return
    raise AssertionError("accepte")


def t_vivant(d, port):
    with Greffon(port, d, 20):
        time.sleep(1); vivant, lignes, _, z = etat(port)
        assert vivant and z["etat"] == 1 and z["palier"] == 1 and z["echecs"] == 0 and z["erreur_fichier"] == 0, lignes
        assert "vivant" in lignes[-5] and "repos" in lignes[-4] and "rien de detourne" in lignes[-3] and "aucune" in lignes[-2] and "0 retards" in lignes[-1]
        assert etat(port)[0]        # une deuxieme connexion, apres la premiere

def t_attente(d, port):
    with Greffon(port, d, 1):
        vivant, lignes, _, z = etat(port); assert not vivant and z["etat"] == 0 and "relancer" in lignes[-1], lignes

def t_stable(d, port):
    with Greffon(port, d, 200):
        time.sleep(1); vivant, _, _, z = etat(port); assert vivant and z["etat"] == 2, z

def t_minimal(d, port):
    open(os.path.join(d, "demarrages.txt"), "w").write("2")
    with Greffon(port, d, 20):
        time.sleep(1); vivant, lignes, _, z = etat(port); assert vivant and z["palier"] == 0 and z["echecs"] == 2 and "palier : minimal" in lignes, lignes

def t_dossier_absent(d, port):
    with Greffon(port, d + "/absent", 20):
        time.sleep(1); vivant, lignes, _, z = etat(port); assert vivant and z["palier"] == 0 and "0xC000003A" in lignes[-1], lignes


def console(port, repondre):
    """une console imitee : repondre(connexion, fichier) ; note les octets recus et le nombre de connexions"""
    s = socket.create_server(("127.0.0.1", port)); vu = dict(connexions=0, recu=b"")
    def servir():
        while True:
            try: c, _ = s.accept()
            except OSError: return
            vu["connexions"] += 1; c.settimeout(4)
            try:
                repondre(c, vu)
                while b := c.recv(999): vu["recu"] += b
            except OSError: pass
            c.close()
    threading.Thread(target=servir, daemon=True).start()
    return s, vu

def zone(signature=b"XPILOT1\0", version=1, taille=36, etat=1, palier=1, compteur=5, echecs=0, erreur=0):
    return struct.pack(">8s6Ii", signature, version, taille, etat, palier, compteur, echecs, erreur)

def donner(*reponses):
    def repondre(c, vu):
        c.sendall(b"201- connected\r\n")
        for r in reponses: vu["recu"] += c.recv(999); c.sendall(r)
        vu["recu"] += c.recv(999); c.sendall(b"200- bye\r\n")
    return repondre

def memoire(b): return b"203- binary\r\n" + struct.pack("<H", len(b) | 0x8000) + b


def t_silence(d, port):
    for repondre, envoye in ((lambda c, vu: None, b""), (lambda c, vu: c.sendall(b"201- connected\r\n"), b"getmemex")):
        s, vu = console(port, repondre); t = time.time()
        refuse(lambda: etat(port, wait=1), TimeoutError)
        assert time.time() - t < 2; time.sleep(.3); s.close(); port += 100
        assert vu["connexions"] == 1 and vu["recu"].startswith(envoye) and b"bye" not in vu["recu"], vu     # rien apres le silence

def t_coupure(d, port):
    for r in (b"", b"203- binary\r\n", b"203- binary\r\n" + struct.pack("<H", 0x8024) + b"XPIL"):
        def repondre(c, vu, r=r): c.sendall(b"201- connected\r\n"); c.recv(999); c.sendall(r); c.shutdown(socket.SHUT_RDWR)
        s, vu = console(port, repondre); refuse(lambda: etat(port), OSError); time.sleep(.2); s.close(); port += 100
        assert vu["connexions"] == 1, vu

def t_mauvaise_zone(d, port):
    for z, texte in ((zone(signature=b"AUTRE\0\0\0"), "absent"), (bytes(36), "absent"), (zone(version=2), "version 2"), (zone(version=3), "version 3"), (zone(version=4), "version 4"), (zone(version=8), "version 8"), (zone(taille=40), "40 octets"),
                     (zone(etat=9), "incoherente"), (zone(palier=7), "incoherente"), (zone()[:20], "illisible"), (zone() + b"1234", "illisible")):
        s, vu = console(port, donner(memoire(z))); refuse(lambda: etat(port), Refused, texte); time.sleep(.1); s.close(); port += 100
        assert vu["connexions"] == 1, vu

def t_refus_xbdm(d, port):
    s, _ = console(port, donner(b"402- file not found\r\n")); refuse(lambda: etat(port), Refused, "402"); s.close()
    s, _ = console(port + 100, lambda c, vu: c.sendall(b"401- max connections\r\n")); refuse(lambda: etat(port + 100), Refused, "401"); s.close()

def t_compteur_arrete(d, port):
    s, _ = console(port, donner(memoire(zone()), memoire(zone()))); vivant, lignes, _, _ = etat(port); s.close()
    assert not vivant and "NE BOUGE PAS" in lignes[-1], lignes

def t_console_redemarree(d, port):      # le compteur recule entre les deux lectures
    s, _ = console(port, donner(memoire(zone(compteur=900)), memoire(zone(compteur=3)))); assert not etat(port)[0]; s.close()

def t_lecture_seule(d, port):
    s, vu = console(port, donner(memoire(zone()), memoire(zone(compteur=8)))); assert etat(port)[0]; time.sleep(.1); s.close()
    lecture = b"getmemex addr=0x%08X length=0x24\r\n" % symbol(GUEST, "xpilot_zone")
    assert vu == dict(connexions=1, recu=lecture * 2 + b"bye\r\n"), vu
    assert not hasattr(Xbdm, "_setmem")

OMNI = rb"\Device\Harddisk0\Partition1\Apps\Omni360\Omni360.xex"
def encours(n=OMNI): return b'202- multiline\r\ntimestamp=0x0\r\nname="' + n + b'"\r\n.\r\n'
MODULES = (b'202- multiline\r\nname="xboxkrnl.exe" base=0x80040000 size=0x00160000 check=0x0 osize=0x10\r\n'
           b'name="hud.xex" base=0x913b0000 size=0x00079000 check=0x0\r\n.\r\n')
INI = b"[Plugins]\r\nplugin5 = \r\n"
FICHIER = b"203- binary\r\n" + struct.pack("<I", len(INI)) + INI

def t_releve(d, port):
    s, vu = console(port, donner(encours(), MODULES, FICHIER)); o = os.path.join(d, "r")
    r = xpilot.releve("127.0.0.1", o, port, 5, .1); time.sleep(.1); s.close()
    assert vu == dict(connexions=1, recu=b'xbeinfo running\r\nmodules\r\ngetfile name="\\Device\\Harddisk0\\Partition1\\launch.ini"\r\nbye\r\n'), vu
    assert open(o + "/launch.ini", "rb").read() == INI and "hud.xex" in open(o + "/modules.txt").read()
    for debut, fin, libre in ((0x91440000, 0x91444000, True), (0x91429000, 0x9142A000, True), (0x91428000, 0x9142C000, False), (0x913A0000, 0x91500000, False)):
        assert xpilot.compte_rendu_releve(*r, debut, fin)[0] == libre, hex(debut)

def t_releve_jeu(d, port):
    s, vu = console(port, donner(encours(rb"\Device\Harddisk0\Partition1\Jeux\Driver\default.xex")))
    refuse(lambda: xpilot.releve("127.0.0.1", d + "/r", port, 5, .1), Refused, "tableau de bord"); time.sleep(.1); s.close()
    assert vu["recu"] == b"xbeinfo running\r\nbye\r\n" and os.listdir(d) == [], vu

def t_releve_silence(d, port):
    def muet(c, vu):
        c.sendall(b"201- connected\r\n")
        for r in (encours(), MODULES): vu["recu"] += c.recv(999); c.sendall(r)
    s, vu = console(port, muet); refuse(lambda: xpilot.releve("127.0.0.1", d + "/r", port, 1, .1), TimeoutError); time.sleep(.3); s.close()
    assert vu["connexions"] == 1 and b"bye" not in vu["recu"] and os.listdir(d + "/r") == ["modules.txt"], vu

def t_releve_refus(d, port):
    s, _ = console(port, donner(encours(), MODULES, b"402- file not found\r\n")); refuse(lambda: xpilot.releve("127.0.0.1", d + "/a", port, 5, .1), Refused, "402"); s.close()
    s, _ = console(port + 100, donner(encours(), MODULES, b"203- binary\r\n" + b"\xff" * 4)); refuse(lambda: xpilot.releve("127.0.0.1", d + "/b", port + 100, 5, .1), Refused, "taille"); s.close()

def t_modules_incompris(d, port):
    refuse(lambda: xpilot.lire_modules(['name="xboxkrnl.exe" base=0x80040000']), Refused, "incompris")
    refuse(lambda: xpilot.lire_modules(['name="a.xex" base=0x1000 size=0x10']), Refused, "noyau")

def t_place(d, port): assert xpilot.place(os.path.join(ICI, "..", "build", "xpilot360.xex")) [0] == 0x91440000

def t_noyau(d, port):
    a, b = (os.urandom(t) for _, t in xpilot.PLAGES)
    s, vu = console(port, donner(encours(), memoire(a), memoire(b))); xpilot.noyau("127.0.0.1", d + "/n", port, 5, .05); time.sleep(.1); s.close()
    assert vu == dict(connexions=1, recu=b"xbeinfo running\r\n" + b"".join(b"getmemex addr=0x%08X length=0x%X\r\n" % p for p in xpilot.PLAGES) + b"bye\r\n"), vu
    assert open(d + "/n/noyau-800C8A00.bin", "rb").read() == a and open(d + "/n/noyau-800BD600.bin", "rb").read() == b

def t_noyau_refus(d, port):
    for reponses, erreur, texte, ordres in (
            ((encours(rb"\jeu\default.xex"),), Refused, "tableau de bord", 0), ((encours(), b"405- access denied\r\n"), Refused, "405", 1),
            ((encours(), memoire(b"1234")), Refused, "illisible", 1)):
        s, vu = console(port, donner(*reponses)); refuse(lambda: xpilot.noyau("127.0.0.1", d + "/n", port, 5, .05), erreur, texte); time.sleep(.1); s.close(); port += 100
        assert vu["connexions"] == 1 and vu["recu"].count(b"getmemex") == ordres and vu["recu"].endswith(b"bye\r\n") and os.listdir(d) == [], vu

def t_noyau_silence(d, port):       # la premiere copie est gardee, plus rien n'est envoye
    def muet(c, vu):
        c.sendall(b"201- connected\r\n")
        for r in (encours(), memoire(bytes(0x400))): vu["recu"] += c.recv(999); c.sendall(r)
    s, vu = console(port, muet); refuse(lambda: xpilot.noyau("127.0.0.1", d + "/n", port, 1, .05), TimeoutError); time.sleep(.3); s.close()
    assert vu["connexions"] == 1 and b"bye" not in vu["recu"] and os.listdir(d + "/n") == ["noyau-800C8A00.bin"], vu

class Disque:
    """une console avec des fichiers ; abime : le prochain envoi de ce fichier est mal ecrit ; muet : silence a cet ordre"""
    def __init__(self, port, ini, abime=None, muet=None, titre=OMNI, dossiers=(), coupe=None, refus=False, partiel=False):
        self.f = {xpilot.LAUNCH_INI: ini}; self.dossiers = set(dossiers); self.abime, self.muet, self.titre, self.ordres, self.coupe, self.refus, self.partiel = abime, muet, titre, [], coupe, refus, partiel
        self.s = socket.create_server(("127.0.0.1", port)); threading.Thread(target=self.servir, daemon=True).start()
    def servir(self):
        while True:
            try: c, _ = self.s.accept()
            except OSError: return
            f = c.makefile("rb"); c.sendall(b"201- connected\r\n")
            for q in f:
                q = q.decode().strip(); self.ordres.append(q); p = q.split('"')[1] if '"' in q else ""
                if self.muet and q.startswith(self.muet) or self.coupe and len(self.ordres) >= self.coupe: continue
                if q.startswith("xbeinfo"): r = encours(self.titre)
                elif q.startswith("dirlist"): r = b"202- m\r\n" + b"".join(b'name="%s" sizehi=0x0 directory\r\n' % d for d in self.dossiers) + b".\r\n"
                elif q.startswith("getfile"): r = b"203- b\r\n" + struct.pack("<I", len(self.f[p])) + self.f[p]
                elif q.startswith("mkdir"): self.dossiers.add(p.rpartition("\\")[2].encode()); r = b"200- OK\r\n"
                elif q.startswith("sendfile") and self.refus: r = b"414- access denied\r\n"
                elif q.startswith("sendfile"):
                    c.sendall(b"204- go\r\n"); b = f.read(int(q.split("length=")[1], 16)); r = b"200- OK\r\n"
                    if self.abime and p.endswith(self.abime): b = b[:-1]; self.abime = None
                    self.f[p] = b[:len(b) // 2] if self.partiel else b
                    if self.partiel: self.partiel = False; continue
                else: r = b"200- bye\r\n"
                c.sendall(r)
                if q == "bye": break
            c.close()

VRAI = b"[Paths]\r\nDefault = Hdd:\\Apps\\Omni360\\Omni360.xex\r\n[Plugins]\r\n; plugin5 = exemple\r\nplugin4 = Hdd:\\bt360.xex\r\nplugin5 = \r\n[Settings]\r\nregion = 0x7fff\r\n"
APRES = VRAI.replace(b"\r\nplugin5 = \r\n", b"\r\nplugin5 = Hdd:\\xpilot360\\xpilot360.xex\r\n")
CHEMIN = xpilot.DOSSIER + "\\xpilot360.xex"
def pose(k, d, port, connu=VRAI): xpilot.installer("127.0.0.1", b"XEX2" * 5000, connu, d + "/s", port, 1, .02, lambda *a: None)
def enleve(port): xpilot.retirer("127.0.0.1", VRAI, APRES, port, 1, .02, lambda *a: None)

def t_installer_retirer(d, port):
    k = Disque(port, VRAI); pose(k, d, port)
    assert k.f == {xpilot.LAUNCH_INI: APRES, CHEMIN: b"XEX2" * 5000} and open(d + "/s/launch.avant.ini", "rb").read() == VRAI
    assert [q.split()[0] for q in k.ordres] == ["xbeinfo", "getfile", "dirlist", "mkdir", "sendfile", "getfile", "sendfile", "getfile", "bye"], k.ordres
    enleve(port); assert k.f[xpilot.LAUNCH_INI] == VRAI; enleve(port); assert k.f[xpilot.LAUNCH_INI] == VRAI
    k.f[xpilot.LAUNCH_INI] = b"autre"; refuse(lambda: enleve(port), Refused, "pas celui"); assert k.f[xpilot.LAUNCH_INI] == b"autre"; k.s.close()

def t_installer_refuse(d, port):
    for kw, texte in ((dict(ini=VRAI + b";"), "change"), (dict(ini=VRAI, dossiers=[b"xpilot360"]), "existe"), (dict(ini=VRAI, titre=b"\\jeu\\default.xex"), "tableau")):
        k = Disque(port, **kw); refuse(lambda: pose(k, d, port), Refused, texte); assert not any(q.startswith(("send", "mkdir")) for q in k.ordres), k.ordres; k.s.close(); port += 100

def t_installer_mal_ecrit(d, port):
    k = Disque(port, VRAI, abime=".xex"); refuse(lambda: pose(k, d, port), Refused, "relecture"); assert k.f[xpilot.LAUNCH_INI] == VRAI; k.s.close()
    k = Disque(port + 100, VRAI, abime="launch.ini"); refuse(lambda: pose(k, d + "/b", port + 100), Refused, "ancien est remis"); assert k.f[xpilot.LAUNCH_INI] == VRAI; k.s.close()

def t_installer_silence(d, port):
    k = Disque(port, VRAI, muet="sendfile"); refuse(lambda: pose(k, d, port), TimeoutError); time.sleep(.1); k.s.close()
    assert k.f == {xpilot.LAUNCH_INI: VRAI} and k.ordres[-1].startswith("sendfile"), k.ordres

def t_ligne_plugin5(d, port):
    assert xpilot.avec_greffon(VRAI) == APRES
    for mauvais in (b"", APRES, VRAI + b"plugin5 = \r\n"): refuse(lambda: xpilot.avec_greffon(mauvais), Refused, "plugin5")

def t_etat_journal(d, port):
    fichier = lambda b: b"203- b\r\n" + struct.pack("<I", len(b)) + b
    s, vu = console(port, donner(memoire(zone()), memoire(zone(compteur=8)), encours(), fichier(b"0"), fichier(b"ligne 1\nligne 2\n"))); t = []
    assert etat(port, textes=t)[0]; time.sleep(.1); s.close()
    assert t[-5:] == ["--- demarrages.txt", "0", "--- xpilot360.log", "ligne 1", "ligne 2"] and vu["connexions"] == 1, (t, vu)
    assert vu["recu"].count(b"getfile") == 2 and vu["recu"].endswith(b"bye\r\n") and not any(m in vu["recu"] for m in (b"sendfile", b"setmem")), vu

HOTE = "127.0.0.1"
def ordre(port, *a): return xpilot.ordonner(HOTE, GUEST, *a, port=port, wait=5)

def t_verifier(d, port):
    with Greffon(port, d, 20):
        time.sleep(1); n, z = ordre(port, zones.VERIFIER); assert n == 1 and zones.reponse(z) == (True, "accepte") and z["mode"] == 0 and z["images"] == 0, z
        assert ordre(port, zones.VERIFIER)[0] == 2
        refuse(lambda: xpilot.lire_mesure(HOTE, GUEST, port + 300, 1), OSError)
        assert zones.texte(xpilot.lire_mesure(HOTE, GUEST, port)) == ["aucune mesure depuis le demarrage"]

def t_verifier_refus(d, port):
    with Greffon(port, d, 20, NOYAU="mot=800C8D08", IMAGES="0"):
        time.sleep(1); bon, t = zones.reponse(ordre(port, zones.VERIFIER)[1])
        assert not bon and "0x800C8D08 : lu 0x48043EFD, attendu 0x48043EFC" in t, t

def t_mesurer(d, port):
    for i, (par_s, reference) in enumerate(((60, None), (30, GUEST))):
        with Greffon(port + 100 * i, d, 20, IMAGES=str(par_s)):
            time.sleep(1); o = f"{d}/m{i}"
            bon, l = xpilot.mesurer(HOTE, GUEST, 40, o, reference, port + 100 * i, 5, lambda *a: None, marge=-37, moments=(.2, 1))
            assert bon and any(f"moyenne : {par_s}.00" in x for x in l) and any("0 images en retard" in x for x in l), l
            assert (reference is None) != any("conforme" in x for x in l), l
            assert sorted(os.listdir(o)) == ["mesure.json", "mesure.txt", "zone.bin"] and os.path.getsize(o + "/zone.bin") == zones.TAILLES[7]

def t_mesure_interrompue(d, port):
    with Greffon(port, d, 20, NOYAU="change=60"):
        time.sleep(1); bon, l = xpilot.mesurer(HOTE, GUEST, 100, d + "/m", None, port, 5, lambda *a: None, marge=-96.5)
        assert not bon and "interrompue" in l[0], l

def t_arreter(d, port):
    with Greffon(port, d, 20):
        time.sleep(1); assert ordre(port, zones.MESURER, 600)[1]["mode"] == 1
        refuse(lambda: xpilot.lire_mesure(HOTE, GUEST, port), Refused, "pas finie")
        assert not zones.reponse(ordre(port, zones.MESURER, 5)[1])[0]
        z = ordre(port, zones.REPOS)[1]; assert z["mode"] == 0 and z["fin"] == 2 and z["images"] > 10, z

def t_verifier_manette(d, port):
    for i, (n, texte) in enumerate((("", "accepte"), ("debranchee", "pas de vraie manette"), ("plein", "0x81A7C064 : lu 0x00000001"), ("droits", "droits"))):
        o = f"{d}/{i}"; os.makedirs(o)
        with Greffon(port + 100 * i, o, 20, NOYAU=n): time.sleep(1); bon, t = zones.reponse(ordre(port + 100 * i, zones.VERIFIER_MANETTE)[1]); assert bon == (n == "") and texte in t, t

def t_appuyer(d, port):
    with Greffon(port, d, 20):
        time.sleep(1); bon, l = xpilot.appuyer(HOTE, GUEST, "a:120 rien:300 droite+lx=-20000:200", None, port, 5); assert bon and "3 etapes sur 3" in l[1], l
        bon, l = xpilot.ecouter(HOTE, GUEST, 1, port, 5); assert bon and any("options 0x0, par jeu.xex (0x82000110)" in x for x in l), l

def t_appuyer_et_mesurer(d, port):
    with Greffon(port, d, 20): time.sleep(1); bon, l = xpilot.appuyer(HOTE, GUEST, "b:300", d + "/m", port, 5); assert bon and any("moyenne : 60.0" in x for x in l), l

def t_appuyer_sans_manette(d, port):
    with Greffon(port, d, 20, NOYAU="debranchee"): time.sleep(1); refuse(lambda: xpilot.appuyer(HOTE, GUEST, "a:120", None, port, 5), Refused, "vraie manette")

def t_appuyer_jeu_muet(d, port):
    with Greffon(port, d, 20, NOYAU="muet"): time.sleep(1); bon, l = xpilot.appuyer(HOTE, GUEST, "a:120", None, port, 5); assert not bon and "delai depasse" in l[0] and "0 etapes" in l[1], l

def t_appuis_arretes(d, port):
    with Greffon(port, d, 20):
        time.sleep(1); n, z = xpilot.connexion(HOTE, port, 5, lambda x: x.ordonner(symbol(GUEST, "xpilot_zone"), zones.APPUYER, pas=pad.lire("a:9000 " * 6))); assert zones.reponse(z)[0] and z["manette_mode"] == 3, z
        refuse(lambda: xpilot.connexion(HOTE, port, 5, lambda x: x.ordonner(symbol(GUEST, "xpilot_zone"), zones.APPUYER, pas=pad.lire("b:100"))), Refused, "appuis en cours")
        z = ordre(port, zones.REPOS)[1]; assert z["manette_mode"] == 0 and z["manette_fin"] == 2, z

def t_lancer(d, port):
    jeu, omni = ("\\Device\\Harddisk0\\Partition1\\" + n for n in ("Jeux\\Dead or Alive 4\\default.xex", "Apps\\Omni360\\Omni360.xex"))
    def jouer(port, avant, apres, chemin, reponse=b"200- OK\r\n", muettes=0, **k):
        etat = dict(nom=avant, muettes=muettes)
        def repondre(c, vu):
            if etat["nom"] != avant and etat["muettes"]: etat["muettes"] -= 1; return c.shutdown(socket.SHUT_RDWR)
            c.sendall(b"201- connected\r\n")
            while q := c.recv(999):
                vu["recu"] += q
                if q.startswith(b"xbeinfo"): c.sendall(f'202- x\r\nname="{etat["nom"]}"\r\n.\r\n'.encode())
                elif q.startswith(b"magicboot"): etat["nom"] = apres; c.sendall(reponse) if reponse else c.shutdown(socket.SHUT_RDWR)
                else: c.sendall(b"200- bye\r\n")
        s, vu = console(port, repondre)
        try: return xpilot.lancer(HOTE, chemin, port, 2, .05, 1, .1), vu
        except Refused as e: return str(e), vu
        finally: time.sleep(.1); s.close()
    r, vu = jouer(port + 1000, omni, omni, omni); assert isinstance(r, list) and vu["recu"].count(b"magicboot") == 1 and b"cold" not in vu["recu"], (r, vu)       # relancer le tableau de bord
    for i, r in enumerate((b"200- OK\r\n", b"")):
        l, vu = jouer(port + 100 * i, omni, jeu, jeu, r, 2); assert jeu in l[0] and vu["recu"].count(b"magicboot") == 1 and b'title="' + jeu.encode() + b'" directory="' + jeu[:-12].encode() + b'"\r\n' in vu["recu"] and b"cold" not in vu["recu"], (l, vu)
    assert omni in jouer(port + 200, jeu, omni, omni)[0][0]
    for i, (a, c, texte) in enumerate(((jeu, jeu.replace("4", "5"), "un jeu est en cours"), (jeu, jeu, "deja en cours"), (omni, "C:\\x.xex", "chemin refuse"), (omni, jeu + '" cold "', "chemin refuse"), (omni, jeu.replace("Jeux", ".."), "chemin refuse"))):
        l, vu = jouer(port + 300 + 100 * i, a, c, c); assert texte in l and b"magicboot" not in vu["recu"], (l, vu)
    l, vu = jouer(port + 900, omni, omni, jeu); assert "pas en cours" in l and vu["recu"].count(b"magicboot") == 1, l

def t_suite_en_texte(d, port):
    assert pad.lire("A:120 lt=255+lx=-32768+bas:1") == [bytes.fromhex("00000078" "1000" "0000" + "0000" * 4), bytes.fromhex("00000001" "0002" "ff00" "8000" + "0000" * 3)] and pad.duree_ms(pad.lire("a:120 b:30")) == 150
    for mauvais in ("", "a", "a:0", "a:10001", "a:-5", "guide:100", "c:100", "lt=256:10", "lx=40000:10", "lx=z:10", "a=1:10", "a:10 " * 33, "a:10000 " * 7, "a:\u0663"): refuse(lambda: pad.lire(mauvais), Refused)

def t_manette_ancien_greffon(d, port):       # la version 2 : aucune ecriture
    t = tete(); s, vu = console(port, donner(memoire(t[:36]), memoire(t))); refuse(lambda: ordre(port, zones.VERIFIER_MANETTE), Refused, "remplacer"); time.sleep(.1); s.close(); assert b"setmem" not in vu["recu"], vu

def t_suite_mal_relue(d, port):       # le numero n'est jamais envoye
    t = zone(version=3, taille=zones.TAILLES[3]) + tete()[36:]; suite = pad.lire("a:120")
    s, vu = console(port, donner(memoire(t[:36]), memoire(t), memoire(bytes(zones.ADRESSE_PAS - zones.FIN2)), b"200- set 16 bytes\r\n", memoire(bytes(16))))
    refuse(lambda: xpilot.connexion(HOTE, port, 5, lambda x: x.ordonner(symbol(GUEST, "xpilot_zone"), zones.APPUYER, pas=suite)), Refused, "relecture"); time.sleep(.1); s.close(); assert vu["recu"].count(b"setmem") == 1, vu

def t_ordre_minimal(d, port):
    open(os.path.join(d, "demarrages.txt"), "w").write("2")
    with Greffon(port, d, 20): time.sleep(1); assert zones.reponse(ordre(port, zones.MESURER, 5)[1]) == (False, "refus : demarrage minimal")

def t_trop_tot(d, port):
    with Greffon(port, d, 1): refuse(lambda: ordre(port, zones.VERIFIER), Refused, "attend encore")

def tete(**k):
    """le debut d'une zone version 2"""
    z = dict.fromkeys(zones.CHAMPS2, 0) | k
    return zone(version=2, taille=zones.TAILLES[2]) + zones.SUITE.pack(*(z[c] for c in zones.CHAMPS2))

def t_ordre_octet_final(d, port):
    """l'ordre exact des ecritures ; sans reponse, ou mal relu, rien de plus n'est envoye"""
    a = symbol(GUEST, "xpilot_zone"); t = tete(ordre_fait=255, ordre_numero=255); corps = struct.pack(">4I", 3, 60, ~3 & 0xFFFFFFFF, ~60 & 0xFFFFFFFF)
    lu = (memoire(t[:36]), memoire(t)); ok = lambda n: b"200- set %d bytes\r\n" % n; apres = tete(ordre_fait=1, ordre_numero=1, resultat=1)
    s, vu = console(port, donner(*lu, ok(16), memoire(corps), ok(1), memoire(apres[:36]), memoire(apres)))
    assert ordre(port, 3, 60)[0] == 1; time.sleep(.1); s.close()
    assert [l for l in vu["recu"].split(b"\r\n") if b"setmem" in l] == [b"setmem addr=0x%08X data=%s" % (a + 36, corps.hex().encode()), b"setmem addr=0x%08X data=01" % (a + 52)], vu
    for reponses, texte, ecrits in (((*lu, ok(16), memoire(bytes(16))), "relecture", 1), ((*lu, ok(8)), "incomplete", 1), ((*lu, b"405- access denied\r\n"), "405", 1),
                                    ((memoire(tete(ordre_numero=4)[:36]), memoire(tete(ordre_numero=4))), "attend encore", 0), ((memoire(zone()),), "etape 1", 0)):
        port += 100; s, vu = console(port, donner(*reponses)); refuse(lambda: ordre(port, 3, 60), Refused, texte); time.sleep(.1); s.close()
        assert vu["recu"].count(b"setmem") == ecrits and vu["recu"].endswith(b"bye\r\n"), vu

def t_calcul(d, port):
    hz = zones.HZ
    def z(temps):
        t = [round(x * hz) + 2**32 - 3 * hz for x in temps]      # l'horloge fait un tour au bout de 3 s
        return dict(images=len(t), fin=1, autres=0, ecart_max=max((b - a for a, b in zip(t, t[1:])), default=0), premiere=t[0] if t else 0, derniere=t[-1] if t else 0,
                    heures=[x & 0xFFFFFFFF for x in t][-1024:], lignes=[((round(s * hz) + 2**32 - 3 * hz) & 0xFFFFFFFF, sum(x <= s for x in temps)) for s in range(11)])
    for par_s in (60, 30, 59.94):
        r = zones.calculer(z([i / par_s for i in range(1, int(10 * par_s) + 1)])); assert abs(r["moyenne"] - par_s) < .001 and r["retard"] == 0 and r["pire_seconde"] >= par_s - 1.01, r
    r = zones.calculer(z([i / 60 for i in range(1, 601) if not 300 < i < 360])); assert abs(r["ecart_max_ms"] - 1000) < 1 and r["retard"] == 1 and r["pire_seconde"] < 2, r    # une pause d'une seconde
    r = zones.calculer(z([i / 60 for i in range(1, 601) if i % 10])); assert r["retard"] == 59 and abs(r["ecart_courant_ms"] - 16.667) < .01, r
    for t in ([], [1.0]): assert zones.calculer(z(t))["moyenne"] is None

def t_reference(d, port):
    for r2, egal in (((700, 1700, 702), True), ((700, 1703, 702), True), ((700, 1690, 702), False), ((700, 1720, 702), False)):
        assert xpilot.comparer_reference((100, 1100, 101), r2)[0] == egal, r2

def t_horloge(d, port):
    for hz, bon in ((49875000, True), (50000000, False)):
        t0 = time.monotonic()
        def repondre(c, vu, hz=hz):
            c.sendall(b"201- connected\r\n"); t = tete(horloge=int((time.monotonic() - t0) * hz) + 10**9); t = t[:24] + struct.pack(">I", int((time.monotonic() - t0) * 10) + 1) + t[28:]
            for b in (t[:36], t): c.recv(999); c.sendall(memoire(b))
            c.recv(999); c.sendall(b"200- bye\r\n")
        s, _ = console(port, repondre); bon_lu, l = xpilot.comparer_horloge(HOTE, GUEST, 1.5, port, 5); s.close(); port += 100
        lu = float(l[0].split("ecart ")[1].split()[0]); assert abs(lu - (0 if bon else .251)) < .12, l       # 0 et 0,25 % se distinguent

ANCIEN, NOUVEAU, AUTRE = b"XEX2" + b"1" * 5000, b"XEX2" + b"2" * 6000, b"XEX2 pas a nous"
CONNUS = {xpilot.somme(ANCIEN): (ANCIEN, b"elf1"), xpilot.somme(NOUVEAU): (NOUVEAU, b"elf2")}
def rempl(port, o, xex=NOUVEAU, wait=1, repris=False): xpilot.remplacer(HOTE, xex, CONNUS[xpilot.somme(xex)][1], CONNUS, o, port, wait, .01, lambda *a: None, repris)
def dossier(k): return {n: v for n, v in k.f.items() if n != xpilot.LAUNCH_INI}

def envois(k): return sum(q.startswith("sendfile") for q in k.ordres)

def t_remplacer_et_retour(d, port):
    k = Disque(port, APRES); k.f[CHEMIN] = ANCIEN; rempl(port, d + "/a")
    assert dossier(k) == {CHEMIN: NOUVEAU} and sorted(os.listdir(d + "/a")) == ["envoi-en-cours", "launch.ini", "remplace.xex", "xpilot360.elf", "xpilot360.xex"], k.f
    rempl(port, d + "/b"); assert dossier(k) == {CHEMIN: NOUVEAU} and envois(k) == 1      # deja fait
    rempl(port, d + "/c", ANCIEN); assert dossier(k) == {CHEMIN: ANCIEN} and envois(k) == 2 and open(d + "/c/xpilot360.elf", "rb").read() == b"elf1"
    assert k.f[xpilot.LAUNCH_INI] == APRES and not any(q.startswith(("delete", "rename")) for q in k.ordres); k.s.close()

def t_remplacer_coupe(d, port):
    """silence a chaque ordre, ou au milieu du fichier : l'outil se tait, et relancer termine"""
    for i in (*range(1, 8), "partiel"):
        k = Disque(port, APRES, partiel=True) if i == "partiel" else Disque(port, APRES, coupe=i); k.f[CHEMIN] = ANCIEN
        try: rempl(port, f"{d}/a{i}", wait=.5); fini = True
        except OSError: fini = False
        n = len(k.ordres); coupe = os.path.exists(f"{d}/a{i}/envoi-en-cours")
        if i == "partiel":
            assert not fini and coupe and k.f[CHEMIN] == NOUVEAU[:3002] and k.ordres[-1].startswith("sendfile"), k.ordres
            refuse(lambda: rempl(port, f"{d}/c"), Refused, "pas ete envoye"); assert k.f[CHEMIN] == NOUVEAU[:3002]       # sans la marque, on n'y touche pas
        else: assert k.f[CHEMIN] in (ANCIEN, NOUVEAU) and n == (i if not fini else k.ordres.index("bye") + 1), (i, k.ordres)
        k.coupe = None; rempl(port, f"{d}/b{i}", repris=coupe); assert dossier(k) == {CHEMIN: NOUVEAU}, (i, k.f); k.s.close(); port += 100

def t_remplacer_refuse(d, port):
    for ini, contenu, texte in ((VRAI, ANCIEN, "ne charge pas"), (APRES, AUTRE, "pas ete envoye")):
        k = Disque(port, ini); k.f[CHEMIN] = contenu; refuse(lambda: rempl(port, d + f"/{port}"), Refused, texte); assert dossier(k) == {CHEMIN: contenu} and envois(k) == 0; k.s.close(); port += 100

def t_remplacer_envoi_refuse(d, port):
    """refuse d'emblee : rien n'a change, un seul essai ; mal ecrit : l'ancien est remis"""
    k = Disque(port, APRES, refus=True); k.f[CHEMIN] = ANCIEN; refuse(lambda: rempl(port, d + "/a"), Refused, "ancien fichier est en place")
    assert k.f[CHEMIN] == ANCIEN and envois(k) == 1 and not os.path.exists(d + "/a/envoi-en-cours"); k.s.close()
    k = Disque(port + 100, APRES, abime=".xex"); k.f[CHEMIN] = ANCIEN; refuse(lambda: rempl(port + 100, d + "/b"), Refused, "ancien fichier est en place")
    assert k.f[CHEMIN] == ANCIEN and envois(k) == 2; rempl(port + 100, d + "/c"); assert dossier(k) == {CHEMIN: NOUVEAU}; k.s.close()

def t_etape1_sauvegardee(d, port): assert len(xpilot.ETAPE1_XEX) == 64

def t_sans_adresse(d, port):
    e = {k: v for k, v in os.environ.items() if k != "XBOX_HOST"}
    p = subprocess.run([sys.executable, os.path.join(ICI, "..", "pc", "xpilot.py"), "etat"], env=e, capture_output=True, text=True)
    assert p.returncode == 1 and "XBOX_HOST" in p.stderr, p

def t_mauvais_elf(d, port):
    f = os.path.join(d, "a"); open(f, "wb").write(b"XEX2"); refuse(lambda: symbol(f, "xpilot_zone"), Refused, "ELF")
    refuse(lambda: symbol(GUEST, "nexiste_pas"), Refused, "nexiste_pas")


def carreaux(large, haut, points, blocs):
    """range les points comme la console, par une autre formule que celle d'ecran.py (celle de xSDK, tiled.c)"""
    b = bytearray(blocs * ((haut + 31) // 32) * 4096)
    for y in range(haut):
        for x in range(large):
            n = ((y >> 5) * blocs + (x >> 5) << 6 | (y >> 1 & 7) << 3 | x & 7) << 2
            o = (y & 1) << 4 | ((x >> 3 & 3) ^ (y >> 3 & 1) << 1) << 6 | (y >> 4 & 1) << 11 | n & 15 | (n >> 4 & 1) << 5 | (n >> 5 & 7) << 8 | n >> 8 << 12
            b[o:o + 4] = points(x, y)
    return bytes(b)

def rvb(x, y): return x * 3 & 255, y * 5 & 255, (x ^ y) & 255
def en_8888(x, y): r, v, b = rvb(x, y); return bytes((b, v, r, 255))
def en_2101010(x, y): r, v, b = rvb(x, y); return struct.pack("<I", 3 << 30 | r << 22 | v << 12 | b << 2)
def attendue(large, haut): return [bytes(c for x in range(large) for c in rvb(x, y)) for y in range(haut)]
def ligne_image(large, haut, pas, forme, n): return f"pitch=0x{pas:x} width=0x{large:x} height=0x{haut:x} format=0x{forme:x} offsetx=0x0 offsety=0x0 framebuffersize=0x{n:x}"

def t_image_decodee(d, port):
    for points, formes in ((en_8888, (0x18280186,)), (en_2101010, (0x182801B6, 0x18280187))):
        brut = carreaux(100, 70, points, 5)
        for f in formes: assert ecran.decoder(ecran.entete(ligne_image(100, 70, 640, f, len(brut))), brut) == (100, 70, attendue(100, 70)), hex(f)
    droit = b"".join(en_8888(x, y) for y in range(70) for x in range(128)); h = dict(pitch=512, width=100, height=70, format=0x86)
    assert ecran.decoder(h, droit)[2] == attendue(100, 70) and ecran.decoder({**h, "format": 6}, b"".join(droit[i:i + 4][::-1] for i in range(0, len(droit), 4)))[2] == attendue(100, 70)
    assert ecran.decoder(dict(pitch=3456, width=864, height=480, format=0x86), bytes(3456 * 480))[0] == 852
    for mauvais in ({"format": 0x92}, {"format": 0x46}, {"width": 0}, {"height": 5000}, {"pitch": 300}, {"height": 71}): refuse(lambda: ecran.decoder({**h, **mauvais}, droit), Refused)

def t_png(d, port):
    p = ecran.png(100, 70, attendue(100, 70)); assert p[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">2I", p[16:24]) == (100, 70)
    n = struct.unpack(">I", p[33:37])[0]; donnees = zlib.decompress(p[41:41 + n]); assert donnees == b"".join(b"\0" + l for l in attendue(100, 70))
    assert struct.unpack(">I", p[41 + n:45 + n])[0] == zlib.crc32(p[37:41 + n]) and p.endswith(b"IEND\xaeB`\x82")

def tete_v2(compteur=5, mode=0):
    z = dict.fromkeys(zones.CHAMPS2, 0); z["mode"] = mode
    return zone(version=2, taille=zones.TAILLES[2], compteur=compteur) + zones.SUITE.pack(*(z[c] for c in zones.CHAMPS2))
def lue(t): return memoire(t[:36]), memoire(t)
TITRE = b"202- x\r\ntimestamp=0x0 checksum=0x0\r\nname=\"\\jeu.xex\"\r\n.\r\n"
def capturer(d, port, *suite, compteur=6, **k):
    s, vu = console(port, donner(*lue(tete_v2()), TITRE, *suite, *lue(tete_v2(compteur))))
    try: return xpilot.capture(HOTE, GUEST, d + "/c", port, k.pop("wait", 3), .01, "console"), vu
    finally: time.sleep(.1); s.close()
def reponse_image(brut, forme=0x18280186): return b"203- binary response follows\r\n" + ligne_image(100, 70, 640, forme, len(brut)).encode() + b"\r\n" + brut

def t_capture(d, port):
    brut = carreaux(100, 70, en_8888, 5); (bon, l), vu = capturer(d, port, reponse_image(brut))
    assert bon and "jeu.xex" in l[0] and "100x70" in l[3] and l[-1].endswith("vivant") and vu["connexions"] == 1 and b"setmem" not in vu["recu"], l
    assert open(d + "/c/capture.brut", "rb").read() == brut and open(d + "/c/capture.png", "rb").read() == ecran.png(100, 70, attendue(100, 70))
    os.remove(d + "/c/capture.png"); assert xpilot.relire_capture(d + "/c")[0] and os.path.exists(d + "/c/capture.png")

def t_capture_portage(d, port):       # comme Driver 2 : l'image fait 1280 de large, la console annonce 640x480
    brut = carreaux(1280, 256, en_8888, 40); e = f"pitch=0xa00 width=0x280 height=0x1e0 format=0x18280186 framebuffersize=0x{len(brut):x}"
    (bon, l), _ = capturer(d, port, b"203- b\r\n" + e.encode() + b"\r\n" + brut); assert not bon and "DOUTEUSE" in l[-2], l
    bon, l = xpilot.relire_capture(d + "/c", 1280); assert not bon and "les 256 premieres" in l[-1] and open(d + "/c/capture-1280.png", "rb").read() == ecran.png(1280, 256, attendue(1280, 256)), l
    for n in (640, 1281, 8192): assert "largeur impossible" in xpilot.relire_capture(d + "/c", n)[1][1]

def image_portage(brut):       # celle de tests/guest.c : un mot par page porte le numero de l'image
    mots = struct.unpack(f">{len(brut) // 4}I", brut); assert len(brut) == 1280 * 736 * 4 and all(m == k * 0x9E3779B1 & 0xFFFFFFFF for k, m in enumerate(mots) if k % 1024)
    return [mots[k] for k in range(0, len(mots), 1024)]

def t_capture_par_le_greffon(d, port):       # sans « screenshot »
    with Greffon(port, d, 20, NOYAU="portage,vue=e,cache", IMAGES="25"):
        time.sleep(1); bon, l = xpilot.capture(HOTE, GUEST, d + "/c", port, 5); e = open(d + "/c/etapes.txt").read(); assert bon and "jeu.xex" in l[0] and "par le greffon" in l[1] and "1280x720" in l[3] and "screenshot" not in e and "copie recue" in e, (l, e)
        assert len(set(image_portage(open(d + "/c/capture.brut", "rb").read()))) == 1 and os.path.exists(d + "/c/capture.png")
        z = xpilot.connexion(HOTE, port, 5, lambda x: zones.lire(x, symbol(GUEST, "xpilot_zone"))); assert z["copie_mode"] == 0 and z["copie_adresse"] == 0 and z["copie_vue"] == 0xE0000000 - 4096, z

def t_capture_sans_repli(d, port):       # le greffon refuse : jamais « screenshot » a sa place
    with Greffon(port, d, 20, NOYAU="portage,trou", IMAGES="25"): time.sleep(1); refuse(lambda: xpilot.capture(HOTE, GUEST, d + "/c", port, 5), Refused, "introuvable")
    assert "screenshot" not in open(d + "/c/etapes.txt").read()

def t_capture_tableau_de_bord(d, port):       # jamais, par aucune methode ; rien n'est demande au greffon
    with Greffon(port, d, 20, NOYAU="portage,bord", IMAGES="25"):
        time.sleep(1)
        for m in (None, "greffon", "console"): refuse(lambda: xpilot.capture(HOTE, GUEST, d + "/c", port, 5, methode=m), Refused, "tableau de bord")
        assert xpilot.connexion(HOTE, port, 5, lambda x: zones.lire(x, symbol(GUEST, "xpilot_zone")))["ordre_fait"] == 0
    assert "screenshot" not in open(d + "/c/etapes.txt").read() and "demandee" not in open(d + "/c/etapes.txt").read()

def t_copie_vieux_greffon(d, port):       # les versions 4 et 5 : aucun ordre ecrit
    for i, v in enumerate((4, 5)):
        t = zone(version=v, taille=zones.TAILLES[v]) + tete_v2()[36:]
        s, vu = console(port + 100 * i, donner(memoire(t[:36]), memoire(t), memoire(bytes(zones.ADRESSE_PAS - zones.FIN2)), memoire(bytes(zones.COPIE.size)))); refuse(lambda: xpilot.copier_image(HOTE, GUEST, f"{d}/{v}", port + 100 * i, 3), Refused, "fige la console"); time.sleep(.1); s.close(); assert b"setmem" not in vu["recu"], vu

def t_capture_couleurs(d, port):       # ce que dit la puce graphique, valeur inconnue comprise
    for i, (n, forme) in enumerate((("", "0x18280186"), (",controle=102", "0x182801b6"), (",controle=202", "0x0"))):
        o = f"{d}/{i}"; os.makedirs(o)
        with Greffon(port + 100 * i, o, 20, NOYAU="portage" + n, IMAGES="25"): time.sleep(1); bon, l = xpilot.capture(HOTE, GUEST, o + "/c", port + 100 * i, 5); assert f"format={forme} " in l[2] and bon == (forme != "0x0"), l

def t_capture_1080(d, port):       # la taille d'Omni360, en deux morceaux
    with Greffon(port, d, 20, NOYAU="portage,grand", IMAGES="25"):
        time.sleep(1); bon, l = xpilot.capture(HOTE, GUEST, d + "/c", port, 5); assert bon and any("1920x1080" in x for x in l) and "2 morceaux" in l[-1] and os.path.getsize(d + "/c/capture.brut") == 1920 * 1088 * 4, l

def t_capture_mouvante(d, port):       # l'image n'a jamais cesse de changer : gardee, mais pas annoncee bonne
    with Greffon(port, d, 20, NOYAU="portage,puce=2000", IMAGES="25"): time.sleep(1); bon, l = xpilot.capture(HOTE, GUEST, d + "/c", port, 5); assert not bon and any("changeait pendant" in x for x in l) and os.path.exists(d + "/c/capture.png"), l

def t_capture_blocs(d, port):       # chaque bloc recu est note ; petits blocs, meme image
    with Greffon(port, d, 5, NOYAU="portage", IMAGES="25"):
        time.sleep(3.5); bon, l = xpilot.capture(HOTE, GUEST, d + "/c", port, 5, bloc=0x4000, repos=.001); e = open(d + "/c/etapes.txt").read()
        assert bon and e.count("octets recus") == 230 and " 16384 octets recus" in e and " 3768320 octets recus" in e and "memoire rendue" in e, (l, e[-400:])

def t_capture_trop_lente(d, port):       # jamais de lecture apres que le greffon a rendu la memoire ; elle est rendue tout de suite
    un = lambda x: zones.lire(x, symbol(GUEST, "xpilot_zone"))
    with Greffon(port, d, 5, NOYAU="portage", IMAGES="25"):
        time.sleep(3.5); refuse(lambda: xpilot.connexion(HOTE, port, 5, lambda x: xpilot.copier(x, symbol(GUEST, "xpilot_zone"), 0, 64, bloc=0x1000, repos=.05, limite=.5)), Refused, "trop lente")
        z = xpilot.connexion(HOTE, port, 5, un); assert z["copie_mode"] == 0 and z["copie_adresse"] == 0, z

def t_capture_silence(d, port):       # la console se fige pendant la lecture : on sait apres quel bloc
    t = zone(version=7, taille=zones.TAILLES[7]) + tete_v2()[36:]; z = lambda f, m: (memoire(t[:36]), memoire(f), memoire(bytes(zones.ADRESSE_PAS - zones.FIN2)), memoire(m), memoire(bytes(16)), memoire(bytes(8)))
    copie = zones.COPIE.pack(3, 1, 1, 0xE0001000, 0x20000, 0, 1280, 720, 1280, 2, 0, 0, 0, 0); f = zone(version=7, taille=zones.TAILLES[7]) + tete(ordre_fait=1, ordre_numero=1, resultat=1)[36:]
    corps = struct.pack(">4I", 7, 64, ~7 & 0xFFFFFFFF, ~64 & 0xFFFFFFFF); vide = bytes(zones.COPIE.size)
    def repondre(c, vu):
        if vu["connexions"] == 1: return donner(*z(t, vide), TITRE)(c, vu)
        c.sendall(b"201- connected\r\n")
        for r in (*z(t, vide), *z(t, vide), b"200- set 16 bytes\r\n", memoire(corps), b"200- set 1 bytes\r\n", *z(f, copie), b"203- binary\r\n" + (struct.pack("<H", 0x4000) + bytes(0x4000)) * 3 + struct.pack("<H", 0xC000) + bytes(0x4000)): vu["recu"] += c.recv(999); c.sendall(r)
    s, vu = console(port, repondre); refuse(lambda: xpilot.capture(HOTE, GUEST, d + "/c", port, 1), TimeoutError); time.sleep(.2); s.close()
    e = open(d + "/c/etapes.txt").read().splitlines(); assert e[-2].endswith(" 65536 octets recus") and "ARRET : TimeoutError" in e[-1] and b"bye" not in vu["recu"][-60:], (e, vu)

def t_capture_suite(d, port):       # la premiere anomalie arrete tout ; rien n'est envoye ensuite
    f = lambda texte, p, prog="jeu.xex", n="s": xpilot.derouler(HOTE, GUEST, texte, prog, f"{d}/{n}", p, 5)
    for faux in ("", "image x0", "image ; danser", "attendre 61", "appui zz:10"): refuse(lambda: f(faux, 1), (Refused, ValueError))
    o = d + "/a"; os.makedirs(o)
    with Greffon(port, o, 20, NOYAU="portage", IMAGES="25"):
        time.sleep(1); bon, l = f("image x2 ; attendre 0.1 ; image", port); assert bon and l[-1].endswith("suite finie") and sorted(os.listdir(d + "/s")) == ["01", "02", "04", "suite.txt"], l
        bon, l = f("image ; appui a:120", port, "autre.xex", "t"); assert not bon and len(l) == 2 and "inattendu" in l[1] and os.listdir(d + "/t") == ["suite.txt"], l
    o = d + "/b"; os.makedirs(o)
    with Greffon(port + 100, o, 20, NOYAU="portage,trou", IMAGES="25"): time.sleep(1); bon, l = f("image ; image ; appui a:120", port + 100, n="u"); assert not bon and len(l) == 2 and "ARRET a l'action 1" in l[1] and not os.path.exists(d + "/u/02"), l
    s, vu = console(port + 200, lambda c, vu: None); bon, l = xpilot.derouler(HOTE, GUEST, "image ; image", "jeu.xex", d + "/v", port + 200, 1); s.close(); assert not bon and "ne repond pas" in l[-1] and vu["connexions"] == 1, (l, vu)

def t_capture_en_morceaux(d, port):
    with Greffon(port, d, 20, NOYAU="portage,peu=0x100000", IMAGES="25"):
        time.sleep(1); n, _ = xpilot.copier_image(HOTE, GUEST, d + "/c", port, 5); assert n == 4 and 1 < len(set(image_portage(open(d + "/c/capture.brut", "rb").read()))) <= 4, n
    o = d + "/peu"; os.makedirs(o)
    with Greffon(port + 100, o, 20, NOYAU="portage,peu=0x1000", IMAGES="25"): time.sleep(1); refuse(lambda: xpilot.copier_image(HOTE, GUEST, d + "/x", port + 100, 5), Refused, "memoire libre")

def t_capture_greffon_refuse(d, port):
    for i, (n, texte) in enumerate((("portage,trou", "introuvable"), ("", "affichage inattendu"))):
        o = f"{d}/{i}"; os.makedirs(o)
        with Greffon(port + 100 * i, o, 20, NOYAU=n, IMAGES="25"): time.sleep(1); refuse(lambda: xpilot.copier_image(HOTE, GUEST, d + "/x", port + 100 * i, 5), Refused, texte)
    t = zone(version=3, taille=zones.TAILLES[3]) + tete_v2()[36:]
    s, vu = console(port + 200, donner(memoire(t[:36]), memoire(t), memoire(bytes(zones.ADRESSE_PAS - zones.FIN2)))); refuse(lambda: xpilot.copier_image(HOTE, GUEST, d + "/x", port + 200, 3), Refused, "remplacer"); time.sleep(.1); s.close(); assert b"setmem" not in vu["recu"], vu

def t_capture_vide(d, port):
    (bon, l), _ = capturer(d, port, reponse_image(bytes(5 * 3 * 4096)), compteur=5); assert not bon and "IMAGE VIDE" in l[-2] and "arrete" in l[-1], l

def t_capture_format_inconnu(d, port):
    (bon, l), _ = capturer(d, port, reponse_image(b"\1" * 61440, 0x1A200152)); assert not bon and "format d'image inconnu : 0x1A200152" in l[3] and os.path.getsize(d + "/c/capture.brut") == 61440 and not os.path.exists(d + "/c/capture.png"), l

def t_capture_refusee(d, port):
    s, vu = console(port, donner(*lue(tete_v2(mode=1)))); refuse(lambda: xpilot.capture(HOTE, GUEST, d + "/c", port, 3), Refused, "mesure"); time.sleep(.1); s.close(); assert b"screenshot" not in vu["recu"], vu
    refuse(lambda: capturer(d, port + 100, b"400- non\r\n"), Refused, "400")
    for i, (r, texte) in enumerate(((ligne_image(100, 70, 640, 0x186, 1 << 30), "impossible"), (ligne_image(100, 70, 640, 0x186, 0), "impossible"), ("pitch=0x280 width=0x64", "sans height"))):
        s, vu = console(port + 200 + 100 * i, donner(*lue(tete_v2()), TITRE, b"203- b\r\n" + r.encode() + b"\r\n")); refuse(lambda: xpilot.capture(HOTE, GUEST, d + "/c", port + 200 + 100 * i, 3, methode="console"), Refused, texte); time.sleep(.1); s.close(); assert b"bye" not in vu["recu"] and vu["connexions"] == 1, vu

def t_capture_coupee(d, port):
    moitie = reponse_image(bytes(61440))[:30000]
    for i, (fin, erreur) in enumerate(((lambda c: c.shutdown(socket.SHUT_RDWR), OSError), (lambda c: None, TimeoutError))):
        def repondre(c, vu, fin=fin):
            c.sendall(b"201- connected\r\n")
            for r in (*lue(tete_v2()), TITRE, moitie): vu["recu"] += c.recv(999); c.sendall(r)
            fin(c)
        s, vu = console(port + 100 * i, repondre); refuse(lambda: xpilot.capture(HOTE, GUEST, d + "/c", port + 100 * i, 1, methode="console"), erreur); time.sleep(.2); s.close(); assert b"bye" not in vu["recu"] and vu["connexions"] == 1 and not os.path.exists(d + "/c/capture.png"), vu; assert open(d + "/c/etapes.txt").read().splitlines()[-1].endswith("screenshot demande")


# Les images occupent le processeur et fausseraient les chronometres des autres : un programme a part (« images »).
# L'horloge se mesure seule, quand le PC ne fait rien d'autre (« horloge »).
def groupe(nom): return "images" if nom.startswith(("t_image", "t_png", "t_capture")) else "horloge" if nom == "t_horloge" else ""
CHOISI = sys.argv[2] if len(sys.argv) > 2 else ""
CHOIX = {k: v for k, v in globals().items() if k.startswith("t_") and groupe(k) == CHOISI}
assert CHOIX, CHOISI
lancer(CHOIX, 25000 if CHOISI else 20000, {'images': 4, 'horloge': 1}.get(CHOISI, 16))      # surtout des attentes
