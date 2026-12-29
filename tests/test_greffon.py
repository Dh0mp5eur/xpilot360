"""test_greffon.py <guest> : la logique du greffon, demarrage apres demarrage, sur un faux noyau."""
import os, subprocess, sys
from outils_test import lancer
GUEST = os.path.abspath(sys.argv[1])
LIGNE = "xpilot360 version 7 : demarrage, palier 1, echecs %d\n"


def demarrer(d, secondes, panne="", vitesse=2000, bilan=False, **env):
    """un demarrage, coupe net a la seconde donnee ; ses appels [(seconde, texte)]"""
    p = subprocess.run(["qemu-ppc", GUEST, "0", d, str(vitesse), str(secondes), panne], capture_output=True, text=True, timeout=60, env={**os.environ, **env})
    assert p.returncode == 9, (p.returncode, p.stdout[-500:], p.stderr)
    out = [(float(l.split(" ", 1)[0]), l.split(" ", 1)[1]) for l in p.stdout.splitlines()]
    b = dict(m.split("=") for m in next(e for _, e in out if e.startswith("bilan")).split()[1:])
    assert int(b["jeu"]) == int(b["xam"]) == int(b["voisins"]) / 2 or "fils" in env.get("NOYAU", ""), b      # XAM et les autres greffons sont toujours prevenus
    demarrer.copies = [e for _, e in out if e.startswith("copie")]
    demarrer.vu = [e.split()[1:] for _, e in out if e.startswith("vu")]
    if bilan: return {k: int(v, 16 if k == "detail" else 10) for k, v in b.items()}
    return [e for e in out if not e[1].startswith(("entree", "bilan", "vu", "copie"))]

def lu(d, nom):
    p = os.path.join(d, nom)
    return open(p).read() if os.path.exists(p) else None

def fichiers(appels): return [(t, e) for t, e in appels if e.startswith("ouvrir")]


def t_rien_avant_15_s(d, _):
    assert demarrer(d, 14.9) == [(0, "attendre 15"), (14.9, "coupure")]
    assert os.listdir(d) == []

def t_demarrage_normal(d, _):
    a = demarrer(d, 20)
    assert fichiers(a) == [(15, "ouvrir lecture demarrages.txt"), (15, "ouvrir ecriture demarrages.txt"), (15, "ouvrir ecriture xpilot360.log")], a
    assert lu(d, "demarrages.txt") == "1" and lu(d, "xpilot360.log") == LIGNE % 0

def t_reussi_apres_60_s(d, _):
    demarrer(d, 74.5); assert lu(d, "demarrages.txt") == "1"
    a = demarrer(d, 300)
    assert lu(d, "demarrages.txt") == "0" and lu(d, "xpilot360.log") == LIGNE % 0 + LIGNE % 1
    assert [e for e in fichiers(a) if e[0] > 15] == [(75, "ouvrir ecriture demarrages.txt")], fichiers(a)

def t_minimal_apres_deux_echecs(d, _):
    demarrer(d, 20); demarrer(d, 20); assert lu(d, "demarrages.txt") == "2"
    a = demarrer(d, 30)
    assert fichiers(a) == [(15, "ouvrir lecture demarrages.txt")], a       # ni journal, ni ecriture
    assert lu(d, "demarrages.txt") == "2" and lu(d, "xpilot360.log") == LIGNE % 0 + LIGNE % 1
    demarrer(d, 100); assert lu(d, "demarrages.txt") == "0"                 # un minimal reussi rend la main
    demarrer(d, 20); assert lu(d, "xpilot360.log").endswith(LIGNE % 0)

def t_fichier_abime(d, _):
    for contenu in ("", "x", "\0", "9"):
        open(os.path.join(d, "demarrages.txt"), "w").write(contenu)
        assert len(fichiers(demarrer(d, 20))) == 1 and lu(d, "xpilot360.log") is None, repr(contenu)

def t_dossier_absent(d, _):
    demarrer(os.path.join(d, "absent"), 100); assert os.listdir(d) == []

def t_pannes(d, _):
    for panne in ("creer", "lire", "ecrire", "vider"):
        open(os.path.join(d, "demarrages.txt"), "w").write("0")
        a = demarrer(d, 100, panne)
        assert not any("xpilot360.log" in e for _, e in a), (panne, a)      # jamais plus que le minimal

HZ = 49875000
def mesurer(d, noyau, fin=60, echecs="0", **env):
    open(os.path.join(d, "demarrages.txt"), "w").write(echecs)      # chaque essai part d'une console saine
    return demarrer(d, fin, bilan=True, NOYAU=noyau, **env)

def t_sans_ordre_rien(d, _):
    b = mesurer(d, "", 100); assert b["images"] == b["fait"] == b["mode"] == b["autres"] == 0 and b["liste"] == 1, b

def t_verifier_n_inscrit_rien(d, _):
    b = mesurer(d, "ordre=2:0:20"); assert (b["resultat"], b["fait"], b["images"], b["liste"]) == (1, 1, 0, 1), b

def t_mesure(d, _):
    for par_s in (60, 30, 59.94, 25):
        b = mesurer(d, "ordre=3:10:20", IMAGES=str(par_s))
        assert (b["resultat"], b["fin"], b["mode"], b["liste"], b["autres"]) == (1, 1, 0, 1, 0) and abs(b["images"] - 10 * par_s) <= .2 * par_s, (par_s, b)
        assert abs((b["images"] - 1) * HZ / b["duree"] - par_s) < .001 and abs(b["ecart"] - HZ / par_s) <= 1 and 10 <= b["lignes"] <= 11, (par_s, b)

def t_fil_en_retard(d, _):      # vu sur la console : la moyenne reste juste, le retrait vient plus tard
    b = mesurer(d, "ordre=3:10:20,retard=29.5"); n = b["images"]
    assert (b["fin"], b["mode"], b["liste"], b["retards"]) == (1, 0, 1, 1) and 780 < n < 860 and abs((n - 1) * HZ / b["duree"] - 60) < .001 and abs(b["tour"] / HZ - 4.1) < .05, b
    b = mesurer(d, "ordre=3:20:20,retard=25"); assert b["fin"] == 1 and 16 <= b["lignes"] <= 18, b      # sans rattrapage : pas de lignes serrees
    b = mesurer(d, "ordre=2:0:20"); assert b["retards"] == 0 and b["tour"] / HZ < .2, b

def t_deux_mesures(d, _):
    b = mesurer(d, "ordre=3:10:20,ordre=3:5:40"); assert b["fait"] == 2 and b["fin"] == 1 and 295 <= b["images"] <= 312 and b["liste"] == 1, b

def t_arret(d, _):
    b = mesurer(d, "ordre=3:600:20,ordre=1:0:25"); assert b["fin"] == 2 and b["liste"] == 1 and 290 <= b["images"] <= 312, b

def t_jeu_change(d, _):
    for quand in (20.05, 20.1, 20.5, 23):
        b = mesurer(d, f"ordre=3:600:20,change={quand}"); assert (b["fin"], b["mode"], b["liste"]) == (3, 0, 1) and b["images"] <= 60 * (quand - 19.6), (quand, b)

def t_occupe(d, _):       # une deuxieme inscription casserait la liste du noyau
    for o in ("3:5:22", "2:0:22"):
        b = mesurer(d, "ordre=3:30:20,ordre=" + o); assert b["resultat"] == 4 and b["fait"] == 2 and b["fin"] == 1 and b["liste"] == 1 and b["images"] > 1700, b

def t_noyau_different(d, _):
    for n, resultat, detail in (("version", 5, 2), ("adresse", 6, 0x125), ("memoire", 7, 0x800BD798), ("mot=800BD798", 7, 0x800BD798), ("mot=800BD924", 7, 0x800BD924),
                                ("mot=800BD840", 7, 0x800BD840), ("mot=800C8D08", 7, 0x800C8D08), ("sansjeu", 8, 0), ("xefu", 9, 0)):
        if n.startswith("mot"): e = dict(IMAGES="0")
        else: e = {}
        b = mesurer(d, n + ",ordre=3:10:20", 30, **e); assert (b["resultat"], b["detail"], b["mode"], b["images"], b["liste"]) == (resultat, detail, 0, 0, 1), (n, b)

def t_ordre_mauvais(d, _):
    for o in ("3:0:20", "3:601:20", "0:0:20", "9:5:20", "99:5:20"):
        b = mesurer(d, "ordre=" + o, 30); assert b["resultat"] == 2 and b["fait"] == 1 and b["images"] == 0 and b["liste"] == 1, (o, b)

def t_minimal_refuse(d, _):
    b = mesurer(d, "ordre=3:5:20", 40, echecs="2"); assert b["resultat"] == 3 and b["images"] == 0 and b["liste"] == 1, b

def t_ordre_avant_15_s(d, _):       # il attend la fin du delai
    b = mesurer(d, "ordre=2:0:1", 14); assert b["fait"] == 0, b

def t_retrait_sans_effet(d, _):
    b = mesurer(d, "sourd,ordre=3:5:20,ordre=3:5:30"); assert b["mode"] == 2 and b["resultat"] == 10 and b["images"] <= 640, b      # inerte, et plus rien n'est pris

def t_inscription_sans_effet(d, _):
    b = mesurer(d, "inscription,ordre=3:5:20", 40); assert (b["resultat"], b["mode"], b["liste"]) == (11, 0, 1), b

def t_plusieurs_fils(d, _):
    b = mesurer(d, "fils,ordre=3:5:20,ordre=3:5:30,ordre=3:600:40,ordre=1:0:45", 50, vitesse=100)
    assert (b["resultat"], b["fait"], b["mode"], b["liste"]) == (1, 4, 0, 1) and b["images"] > 300, b

def appuis(d, noyau, fin=40, **env):
    """(bilan, ce que le jeu a vu : [(seconde, resultat, boutons, lx)])"""
    b = mesurer(d, noyau, fin, **env); return b, [(float(t), int(r), int(x, 16), int(l)) for t, r, x, l in demarrer.vu]
A, DROITE, B = 0x1000, 8, 0x2000
SUITE = "suite=120/1000/0;300/0/0;200/8/-20000,"

def t_verifier_manette(d, _):
    b, vu = appuis(d, "ordre=4:0:20"); assert (b["resultat"], b["entree"], b["lectures"], vu) == (1, 1, 0, []), b

def t_appuyer(d, _):
    for par_s in (60, 30, 59.94):
        b, vu = appuis(d, SUITE + "ordre=6:3:20", IMAGES=str(par_s)); i = 1 / par_s + .002
        assert (b["resultat"], b["entree"], b["mmode"], b["mfin"], b["etapes"], b["guide"], b["absentes"]) == (1, 1, 0, 1, 3, 0, 0), b
        assert [v[1:] for v in vu] == [(0, A, 0), (0, 0, 0), (0, DROITE, -20000), (0, 0, 0)], vu
        for (t0, *_), (t1, *_), prevu in zip(vu, vu[1:], (.12, .3, .2)): assert prevu - .002 <= t1 - t0 <= prevu + i, (par_s, vu)

def t_ecouter(d, _):
    b, vu = appuis(d, "ordre=5:10:20"); assert (b["resultat"], b["entree"], b["mfin"], b["ajouts"], vu) == (1, 1, 1, 0, []) and 595 <= b["lectures"] <= 615, b

def t_vraie_manette_gardee(d, _):     # ses boutons restent, les notres s'ajoutent
    b, vu = appuis(d, SUITE + "tenu=2008,ordre=6:3:20"); assert [v[2] for v in vu] == [0x2008, 0x2008 | A, 0x2008, 0x2008, 0x2008] and [v[3] for v in vu] == [0, 0, 0, -20000, 0], vu

def t_sans_manette(d, _):
    b, vu = appuis(d, SUITE + "debranchee,ordre=6:3:20"); assert (b["resultat"], b["detail"], b["entree"], b["lectures"]) == (12, 0, 1, 0) and len(vu) == 1, (b, vu)

def t_jeu_lent(d, _):       # 5 images par seconde : chaque etape est vue quand meme
    b, vu = appuis(d, "suite=50/1000/0;50/0/0;50/2000/0,ordre=6:3:20", IMAGES="5"); assert [v[2] for v in vu] == [A, 0, B, 0] and b["etapes"] == 3 and vu[1][0] - vu[0][0] > .35, (b, vu)

def t_jeu_qui_ne_lit_plus(d, _):
    b, vu = appuis(d, SUITE + "muet,ordre=6:3:20"); assert (b["mfin"], b["entree"], b["mmode"], vu) == (4, 1, 0, []), b

def t_appui_et_greffon_en_retard(d, _):       # 4 s sans le fil du greffon : aucun bouton coince
    b, vu = appuis(d, SUITE + "ordre=6:3:20,retard=20.05"); assert vu[-1][2] == 0 and vu[-1][0] - vu[0][0] < .72 and b["retards"] == 1 and b["entree"] == 1, (b, vu)

def t_limite_sans_le_greffon(d, _):       # le jeu ne lit pas lui-meme et le greffon est en retard : les ajouts cessent a l'heure
    b, vu = appuis(d, "interne,suite=" + ";".join(["50/1000/0"] * 32) + ",ordre=6:32:20,retard=26"); assert b["mfin"] == 4 and b["entree"] == 1 and 28 < vu[-1][0] < 28.5 and vu[-1][2] == 0 and b["tour"] > 4 * HZ, (b, vu)

def t_appui_arrete(d, _):
    b, vu = appuis(d, "suite=9000/1000/0,ordre=6:1:20,ordre=1:0:22"); assert b["mfin"] == 2 and b["entree"] == 1 and 1.8 < vu[-1][0] - vu[0][0] < 2.3 and vu[-1][2] == 0, (b, vu)

def t_appui_jeu_change(d, _):
    b, vu = appuis(d, "suite=9000/1000/0,ordre=6:1:20,change=22"); assert (b["mfin"], b["mmode"], b["entree"]) == (3, 0, 1) and vu[-1][2] == 0 and vu[-1][0] < 22.3, (b, vu)

def t_guide_ouvert(d, _):       # rien n'est ajoute tant que le Guide est la
    b, vu = appuis(d, "suite=5000/1000/0,ordre=6:1:20,guide=22"); assert [v[2] for v in vu] == [A, 0, A, 0] and .9 < vu[2][0] - vu[1][0] < 1.2 and b["guide"] > 50, (b, vu)

def t_appuis_repetes(d, _):     # le relais sert de nouveau
    b, vu = appuis(d, "suite=100/1000/0,ordre=6:1:20,ordre=6:1:22,ordre=5:1:24,ordre=6:1:27"); assert (b["resultat"], b["fait"], b["entree"]) == (1, 4, 1) and [v[2] for v in vu] == [A, 0] * 3, (b, vu)

def t_appui_et_mesure(d, _):
    b, vu = appuis(d, SUITE + "ordre=3:10:20,ordre=6:3:22"); assert b["fait"] == 2 and b["resultat"] == 1 and b["fin"] == 1 and b["liste"] == 1 and b["entree"] == 1 and len(vu) == 4 and 595 <= b["images"] <= 615, (b, vu)

def t_manette_occupee(d, _):
    b, vu = appuis(d, "suite=5000/1000/0,ordre=6:1:20,ordre=5:3:21"); assert b["resultat"] == 4 and b["mfin"] == 1 and b["entree"] == 1, b

def t_suite_mauvaise(d, _):
    for s, n in (("0/1000/0", 1), ("10001/1000/0", 1), ("100/400/0", 1), ("100/1000/0", 0), ("100/1000/0", 33), ("100/1000/0", 2), (";".join(["10000/0/0"] * 7), 7)):
        b, vu = appuis(d, f"suite={s},ordre=6:{n}:20", 30); assert (b["resultat"], b["entree"], b["lectures"], vu) == (2, 1, 0, []), (s, n, b)
    for duree in (0, 61): assert appuis(d, f"ordre=5:{duree}:20", 30)[0]["resultat"] == 2

def t_xam_different(d, _):
    for n, resultat, detail in (("version", 5, 2), ("adresse", 6, 0x191), ("plein", 13, 0x81A7C064), ("droits", 14, 0x81A7C000), ("sansjeu", 8, 0), ("xefu", 9, 0),
                                ("memoire", 7, 0x816F14E8), ("mot=816F1680", 7, 0x816F1680), ("mot=816F16B8", 7, 0x816F16B8)):
        b, vu = appuis(d, n + ",suite=100/1000/0,ordre=6:1:20", 30, IMAGES="0"); assert (b["resultat"], b["detail"], b["entree"] or "adresse" in n, b["mmode"]) == (resultat, detail, 1, 0), (n, b)

def t_autre_greffon_apres_nous(d, _):       # son detournement n'est pas efface ; plus aucun ordre
    b, vu = appuis(d, "suite=9000/1000/0,autre,ordre=6:1:20,ordre=5:2:35"); assert (b["mmode"], b["entree"], b["resultat"]) == (2, 0, 10), b

def t_manette_plusieurs_fils(d, _):
    b, vu = appuis(d, "fils,suite=100/1000/0;100/0/0,ordre=6:2:20,ordre=6:2:23,ordre=5:2:26,ordre=6:2:30", 35, vitesse=100); assert (b["resultat"], b["fait"], b["entree"], b["mmode"]) == (1, 4, 1, 0), b

IMAGE = 1280 * 736 * 4
def copier(d, noyau, fin=30, **env):
    b = mesurer(d, "portage," + noyau, fin, **env); return b, list(demarrer.copies)

def t_copie(d, _):
    for par_s in (25, 60):
        b, c = copier(d, "ordre=7:64:20,ordre=8:0:24", IMAGES=str(par_s)); assert c == [f"copie 1 octets={IMAGE} premiere=0 bonne"] and (b["resultat"], b["cmode"], b["cfin"], b["pris"], b["fait"], b["liste"]) == (1, 0, 1, 0, 2, 1), (b, c)
    b, c = copier(d, "ordre=7:64:20"); assert (b["cmode"], b["pris"]) == (3, 1), b

def t_copie_autres_vues(d, _):       # les jeux du commerce
    for n in ("vue=c", "vue=e", "vue=e,cache", "cache"):
        b, c = copier(d, n + ",ordre=7:12:20,ordre=8:0:22,ordre=7:3083:24,ordre=8:0:26"); assert c == ["copie 1 octets=1966080 premiere=0 bonne", "copie 3 octets=1802240 premiere=12 bonne"] and (b["cmode"], b["pris"], b["liste"]) == (0, 0, 1), (n, b, c)

def t_copie_par_morceaux(d, _):       # peu de memoire : le PC demande moins
    b, c = copier(d, "peu=2000000,ordre=7:64:20"); assert (b["resultat"], b["detail"], b["cmode"], b["pris"], c) == (16, IMAGE, 0, 0, []), b
    b, c = copier(d, "peu=2000000,ordre=7:12:20,ordre=8:0:22,ordre=7:3083:24"); assert c == ["copie 1 octets=1966080 premiere=0 bonne", "copie 3 octets=1802240 premiere=12 bonne"], (b, c)

def t_copie_memoire_comptee(d, _):       # 920 pages pour l'image, 512 gardees
    for pages, extra, bon, rendus in (("1432/3", "", 1, 1), ("1431/3", "", 0, 0), ("3/1432", ",systeme", 1, 1), ("3/1431", ",systeme", 0, 0),
                              ("20000/1000", ",systeme", 0, 1), ("20000/3000", ",aveugle", 0, 0)):       # avant-derniere : prise, vue trop chere, rendue
        b, c = copier(d, f"pages={pages}{extra},ordre=7:64:20,ordre=8:0:24"); assert (len(c), b["rendus"], b["pris"], b["cmode"], b["liste"]) == (bon, rendus, 0, 0, 1), (pages, extra, b, c)

def t_boite_noire(d, _):       # chaque etape est sur le disque avant d'etre faite
    copier(d, "ordre=7:64:20,ordre=8:0:24"); l = [x.split(" ; ")[0] for x in lu(d, "xpilot360.log").splitlines()[1:]]
    attendu = ["ordre 1 recu", "copie : demande", "copie : memoire prise", "copie 1 : s'inscrit", "copie 1 : inscrite", "ordre 1 : 7", "copie 1 : se retire", "copie 1 : fin 1", "ordre 2 recu", "copie 1 : rend", "ordre 2 : 8"]
    assert len(l) == len(attendu) and all(x.startswith(a) for x, a in zip(l, attendu)), l

def t_copie_grande_image(d, _):       # 1920x1080 : jamais plus de 4 Mo a la fois
    b, c = copier(d, "grand,ordre=7:64:20,ordre=8:0:24"); assert b["rendus"] == 1 and "copie : demande 4177920 octets" in lu(d, "xpilot360.log") and "4177920 octets, duree" in lu(d, "xpilot360.log"), (b, c)

def t_copie_puce_occupee(d, _):       # la puce graphique travaille encore : attendre, sinon recommencer, sinon le dire
    for puce, essais, bon in ((8, "1 essais, 0 ecarts", "bonne"), (45, "1 essais, 0 ecarts", "bonne"), (90, "2 essais, 0 ecarts", "bonne"), (2000, "3 essais", "MELANGEE")):
        b, c = copier(d, f"puce={puce},ordre=7:64:20,ordre=8:0:24"); j = lu(d, "xpilot360.log"); assert len(c) == 1 and c[0].endswith(bon) and essais in j and (puce < 2000 or "3 essais, 0 ecarts" not in j) and (b["cmode"], b["pris"], b["liste"]) == (0, 0, 1), (puce, b, c, j)

def t_copie_rendue_seule(d, _):       # le PC se tait
    b, _ = copier(d, "ordre=7:64:20", 79); assert b["cmode"] == 3, b
    b, _ = copier(d, "ordre=7:64:20", 83); assert (b["cmode"], b["pris"], b["cfin"]) == (0, 0, 1), b

def t_copie_jeu_quitte(d, _):
    b, _ = copier(d, "ordre=7:64:20,change=25", 28); assert (b["cmode"], b["pris"]) == (0, 0), b
    b, _ = copier(d, "ordre=7:64:20,change=25,disparait", 28); assert (b["cmode"], b["pris"]) == (0, 0), b      # ne rend pas une memoire disparue
    b, c = copier(d, "ordre=7:64:20,change=21", 28, IMAGES="0.02"); assert (b["cmode"], b["cfin"], b["pris"], b["liste"], c) == (0, 3, 0, 1, []), b

def t_copie_sans_image(d, _):
    b, c = copier(d, "ordre=7:64:20", 28, IMAGES="0.02"); assert (b["cmode"], b["cfin"], b["pris"], b["liste"], c) == (0, 4, 0, 1, []), b
    b, c = copier(d, "ordre=7:64:20,ordre=1:0:21", 28, IMAGES="0.02"); assert (b["cmode"], b["cfin"], b["pris"], b["liste"], b["resultat"]) == (0, 2, 0, 1, 1), b

def t_copie_trop_lente(d, _):       # le jeu n'est jamais retenu plus d'une seconde environ
    b, c = copier(d, "lent,ordre=7:64:20"); assert (b["cmode"], b["cfin"], b["pris"], c) == (0, 4, 0, []), b

def t_copie_refusee(d, _):
    for n in ("trou", "vue=c,trou"): b, c = copier(d, n + ",ordre=7:64:20"); assert (b["cmode"], b["cfin"], b["pris"], b["liste"], c) == (0, 5, 0, 1, []), b
    for ordre, extra, r in (("7:64", ",tordu", 17), ("7:%d" % (23 * 256 + 1), "", 17), ("7:0", "", 2), ("7:65", "", 2), ("7:65537", "", 2), ("7:64", ",sansjeu", 8), ("7:64", ",xefu", 9), ("7:64", ",memoire", 7), ("7:64", ",inscription", 11)):
        b, c = copier(d, f"ordre={ordre}:20{extra}", 25); assert (b["resultat"], b["cmode"], b["pris"], b["liste"], c) == (r, 0, 0, 1, []), (ordre, extra, b)
    assert mesurer(d, "ordre=7:64:20", 25)["resultat"] == 17       # affichage eteint

def t_copie_et_mesure(d, _):       # jamais ensemble, et la mesure marche apres
    b, _ = copier(d, "ordre=3:10:20,ordre=7:64:22", 40); assert (b["resultat"], b["fin"], b["pris"]) == (4, 1, 0), b
    b, _ = copier(d, "ordre=7:64:20,ordre=3:5:22"); assert b["resultat"] == 4, b
    b, c = copier(d, "ordre=7:64:20,ordre=8:0:22,ordre=3:5:23"); assert (b["resultat"], b["fin"], len(c)) == (1, 1, 1) and 295 <= b["images"] <= 315, b

def t_copie_sans_retrait(d, _):       # le noyau appelle encore : la memoire n'est jamais rendue, plus aucun ordre
    b, _ = copier(d, "sourd,ordre=7:64:20,ordre=2:0:24"); assert (b["cmode"], b["pris"], b["resultat"]) == (2, 1, 10), b

def t_copie_plusieurs_fils(d, _):
    b, c = copier(d, "fils,ordre=7:64:20,ordre=8:0:23,ordre=7:64:25,ordre=8:0:28", vitesse=100); assert (b["resultat"], b["cmode"], b["pris"], b["fait"], b["liste"]) == (1, 0, 0, 4, 1), (b, c)

def t_pas_de_fil(d, _):
    p = subprocess.run(["qemu-ppc", GUEST, "0", d, "1", "0", "fil"], capture_output=True, text=True, timeout=20)
    assert p.returncode == 4 and "entree 0" in p.stdout, p


lancer(dict(globals()), 0, 6)
