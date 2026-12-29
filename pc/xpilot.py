#!/usr/bin/env python3
r"""xpilot360, cote PC.

XBOX_HOST=<adresse> pc/xpilot.py etat [--journal] [--elf <celui du .xex installe>]
XBOX_HOST=<adresse> pc/xpilot.py noyau | systeme
XBOX_HOST=<adresse> pc/xpilot.py releve | installer [--xex build/xpilot360.xex]
XBOX_HOST=<adresse> pc/xpilot.py retirer | remplacer [--retour]
XBOX_HOST=<adresse> pc/xpilot.py verifier | mesurer [--secondes 60] [--reference <ELF du jeu>] | resultats | arreter
XBOX_HOST=<adresse> pc/xpilot.py horloge [--secondes 300]
XBOX_HOST=<adresse> pc/xpilot.py verifier-manette | ecouter [--secondes 10] | appuyer "a:120 rien:300 droite:120" [--mesure]
XBOX_HOST=<adresse> pc/xpilot.py lancer '\Device\Harddisk0\Partition1\Jeux\<jeu>\default.xex'
XBOX_HOST=<adresse> pc/xpilot.py suite "image x3 ; appui gauche:120 ; attendre 1 ; image" --programme omni360.xex [--bloc 64] [--pause 0]
XBOX_HOST=<adresse> pc/xpilot.py capture [--par greffon|console] [--bloc 64] [--pause 0] | capture --relire essais/<date> [--largeur 1280]

etat : une connexion XBDM, deux lectures de la zone du greffon a 2,5 s d'intervalle. N'ecrit rien sur la console.
--journal : lit aussi, par la meme connexion, le programme en cours, le journal et le fichier des demarrages.
releve : une connexion XBDM, trois lectures : programme en cours (arret si ce n'est pas un tableau de bord), modules
charges, launch.ini. Copies dans sauvegardes/<date>/. Dit si la place du greffon est libre. N'ecrit rien sur la console.

noyau : une connexion XBDM depuis un tableau de bord ; copie 2,5 Ko du code du noyau autour de VdSwap dans
sauvegardes/<date>/, puis outils/noyau.py les analyse sur le PC. N'ecrit rien sur la console.

systeme : une connexion XBDM depuis un tableau de bord ; copie le code de XAM et du noyau (environ 7 Mo) dans
sauvegardes/<date>/, pour outils/manette.py. N'ecrit rien sur la console.

installer : cree Hdd1\xpilot360, y envoie le .xex, puis ajoute le greffon a la ligne plugin5, vide, de launch.ini.
Refuse si launch.ini a change depuis le dernier releve. Ne redemarre rien.
remplacer : met la version de build/ a la place du greffon installe, sans toucher a launch.ini ; l'ancien reste a cote
sous un autre nom. --retour : remet la version de l'etape 1. Coupe en route : relancer la meme commande. Ne redemarre rien.

verifier : le greffon compare le noyau a ce qu'il attend. N'inscrit rien.
mesurer : images par seconde du programme en cours, dans essais/<date>/. Se retire seul a la fin.
--reference : compare avec le compteur d'images d'un portage xSDK. resultats : relit la derniere mesure. arreter : la coupe.
verifier-manette : le greffon controle XAM et la vraie manette, sans rien changer.
ecouter : compte qui lit la manette. appuyer : joue une suite en joueur 1, en plus de la vraie manette ; --mesure : mesure
aussi les images par seconde. Le greffon se retire seul. arreter : relache tout.
lancer : demarre un programme du disque (« magicboot », sans « cold »), seulement depuis un tableau de bord, ou pour revenir a
un tableau de bord, ou le relancer. La console ne repond plus pendant quelques secondes : seule commande qui reessaie, 60 s au plus.
capture : une image de l'ecran, dans essais/<date>/capture.png, copiee par le greffon ; le jeu s'arrete environ 0,2 s. Refuse
pendant une mesure, et sur un tableau de bord (la console s'y est figee). --par console : par « screenshot » de XBDM, suspect d'un plantage ; jamais employe sans le demander,
meme si le greffon refuse. --relire : refait l'image depuis les octets gardes, sans la console ;
--largeur : la vraie largeur, quand « screenshot » annonce 640x480 et n'envoie que le haut.
--bloc : Ko lus a la fois ; --pause : ms entre deux lectures. etapes.txt note chaque bloc recu.
suite : plusieurs actions, separees par « ; ». Avant chacune, verifie que le programme en cours est le bon. S'arrete a la
premiere chose anormale (refus, silence, image douteuse) : rien de ce qui suit n'est envoye. Tout est dans essais/<date>/.
horloge : compare l'horloge de la console a celle du PC, deux courtes connexions.

retirer : remet le launch.ini d'avant l'installation, seulement si celui de la console est encore le notre.

L'ELF doit etre celui du .xex installe : par defaut, le dernier garde dans sauvegardes/. Code de sortie 0 seulement si le compteur avance.
"""
import argparse, glob, hashlib, json, os, re, struct, sys, time
import ecran, image, pad, zone
from xbdm import Refused, Xbdm, symbol

RACINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
XEX = os.path.join(RACINE, "build", "xpilot360.xex")
LAUNCH_INI = r"\Device\Harddisk0\Partition1\launch.ini"
DISQUE = r"\Device\Harddisk0\Partition1"
DOSSIER = DISQUE + r"\xpilot360"
LIGNE = rb"plugin5 = Hdd:\xpilot360\xpilot360.xex"
LECTURE_MAX_S = 40      # le greffon rend la memoire au bout de 60 s : ne jamais la lire apres
SAUVEGARDES = os.path.join(RACINE, "sauvegardes")
# Code du noyau 17559 a relire avant de s'inscrire : debut, taille.
PLAGES = ((0x800C8A00, 0x400), (0x800BD600, 0x600))
TABLEAUX = ("\\aurora.xex", "\\omni360.xex")
ETAPE1_XEX = "721bf4a957877cd42600fb7b4501b9093251ad8cc43dc4f51dbc180cbe0a6003"


def etat(host, elf, port=730, wait=10, ecart=2.5, textes=None):
    """les deux lectures ; apres un silence, coupe sans rien envoyer de plus"""
    adresse = symbol(elf, "xpilot_zone")
    x = Xbdm(host, port, wait)
    try:
        avant = zone.lire(x, adresse)
        time.sleep(ecart)
        apres = zone.lire(x, adresse)
        if textes is not None:
            textes += x.lines("xbeinfo running")
            for nom in ("demarrages.txt", "xpilot360.log"):
                time.sleep(ecart / 5)
                textes.append(f"--- {nom}")
                textes += x.getfile(DOSSIER + "\\" + nom).decode("latin-1").splitlines()
    except OSError:
        x.cut()
        raise
    except BaseException:
        x.close()
        raise
    x.close()
    return adresse, avant, apres


def compte_rendu(adresse, avant, apres):
    """(vivant, lignes)"""
    vivant = apres["compteur"] > avant["compteur"]
    lignes = [f"greffon version {apres['version']}, zone 0x{adresse:08X}", "etat : " + zone.ETATS[apres["etat"]]]
    if apres["etat"] == 0:
        return False, lignes + ["pas encore de compteur : relancer dans 20 s"]
    lignes += [f"palier : {zone.PALIERS[apres['palier']]}", f"demarrages rates avant celui-ci : {apres['echecs']}",
               f"compteur : {avant['compteur']} puis {apres['compteur']} : " + ("vivant" if vivant else "NE BOUGE PAS (retard possible : relire dans une minute)")]
    if apres["version"] >= 2:
        lignes.append("mode : " + zone.MODES[apres["mode"]])
        if apres["version"] >= 3:
            lignes.append("manette : " + zone.MODES_MANETTE[apres["manette_mode"]])
        if apres["version"] >= 4:
            lignes.append("copie de l'image : " + zone.MODES_COPIE[apres["copie_mode"]])
        lignes.append(f"plus long retard du greffon : {apres['tour_max'] / zone.HZ:.1f} s, {apres['retards']} retards de plus d'une seconde")
    if apres["erreur_fichier"]:
        lignes.append(f"erreur du fichier des demarrages : 0x{apres['erreur_fichier'] & 0xFFFFFFFF:08X}")
    return vivant, lignes


def place(xex):
    """debut et fin en memoire du .xex, lus dans son en-tete"""
    d = open(xex, "rb").read(0x4000)
    if d[:4] != b"XEX2":
        raise Refused(f"{xex} : pas un XEX2")
    s = struct.unpack_from(">I", d, 16)[0]
    base = struct.unpack_from(">I", d, s + 0x110)[0]
    return base, base + struct.unpack_from(">I", d, s + 4)[0]


def lire_modules(lignes):
    """[(nom, debut, fin)] ; une ligne incomprise est une erreur : elle pourrait cacher un module"""
    out = []
    for l in lignes:
        nom, base, taille = (re.search(r, l) for r in (r'\bname="([^"]*)"', r"\bbase=0x([0-9a-fA-F]+)", r"\bsize=0x([0-9a-fA-F]+)"))
        if not (nom and base and taille):
            raise Refused(f"module incompris : {l}")
        out.append((nom[1], int(base[1], 16), int(base[1], 16) + int(taille[1], 16)))
    if not any(n.lower() == "xboxkrnl.exe" for n, _, _ in out):
        raise Refused("liste des modules sans le noyau : incomplete")
    return sorted(out, key=lambda m: m[1])


def releve(host, dossier, port=730, wait=10, pause=.5):
    """le programme en cours et les modules ; chaque lecture est gardee telle quelle des qu'elle est faite"""
    x = Xbdm(host, port, wait)
    try:
        lignes = x.lines("xbeinfo running")
        nom = next((m[1] for l in lignes if (m := re.search(r'name="([^"]*)"', l))), None)
        if not nom or not nom.lower().endswith(TABLEAUX):
            raise Refused(f"pas sur un tableau de bord ({nom}) : rien d'autre n'est lu")
        os.makedirs(dossier)
        time.sleep(pause)
        modules = x.lines("modules")
        with open(os.path.join(dossier, "modules.txt"), "x", encoding="latin-1") as f:
            f.write("\n".join(modules) + "\n")
        time.sleep(pause)
        ini = x.getfile(LAUNCH_INI)
        with open(os.path.join(dossier, "launch.ini"), "xb") as f:
            f.write(ini)
    except OSError:
        x.cut()
        raise
    except BaseException:
        x.close()
        raise
    x.close()
    return nom, modules, ini


def avec_greffon(ini):
    """launch.ini avec notre ligne a la place de plugin5, vide ; tout le reste a l'octet pres"""
    if len(re.findall(rb"(?mi)^[ \t]*plugin5\b", ini)) != 1:
        raise Refused("launch.ini : il faut une seule ligne plugin5")
    neuf, n = re.subn(rb"(?mi)^plugin5[ \t]*=[ \t]*(?=\r?$)", lambda m: LIGNE, ini)
    if n != 1:
        raise Refused("launch.ini : plugin5 n'est pas vide")
    return neuf


def ecrire(chemin, donnees):
    with open(chemin, "xb") as f:
        f.write(donnees)


def chemin_dernier(motif):
    trouves = sorted(glob.glob(os.path.join(SAUVEGARDES, "*", motif)))
    if not trouves:
        raise Refused(f"aucune sauvegarde {motif}")
    return trouves[-1]


def dernier(motif):
    return open(chemin_dernier(motif), "rb").read()


def session(host, travail, port, wait):
    """une connexion depuis un tableau de bord ; apres un silence, plus rien n'est envoye"""
    x = Xbdm(host, port, wait)
    try:
        nom = next((m[1] for l in x.lines("xbeinfo running") if (m := re.search(r'name="([^"]*)"', l))), None)
        if not nom or not nom.lower().endswith(TABLEAUX):
            raise Refused(f"pas sur un tableau de bord ({nom}) : rien n'est fait")
        travail(x)
    except OSError:
        x.cut()
        raise
    except BaseException:
        x.close()
        raise
    x.close()


def noyau(host, dossier, port=730, wait=10, pause=.5):
    """copie les PLAGES ; chacune est gardee des qu'elle est lue"""
    def travail(x):
        for debut, taille in PLAGES:
            time.sleep(pause)
            octets = x.read(debut, taille)
            os.makedirs(dossier, exist_ok=True)
            ecrire(os.path.join(dossier, f"noyau-{debut:08X}.bin"), octets)
    session(host, travail, port, wait)


def systeme(host, dossier, port=730, wait=10, pause=.02):
    """copie le code de XAM et du noyau, puis verifie que la console vit encore ; rend les lignes du compte rendu"""
    lignes = []
    def travail(x):
        m = {n.lower(): (a, b) for n, a, b in lire_modules(x.lines("modules"))}
        for nom, court in (("xam.xex", "xam"), ("xboxkrnl.exe", "noyau")):
            if nom not in m:
                raise Refused(f"{nom} : pas dans la liste des modules")
            debut, fin = m[nom]
            lus = []
            def garder(adresse, octets):
                os.makedirs(dossier, exist_ok=True)
                ecrire(os.path.join(dossier, f"{court}-{adresse:08X}.bin"), octets)
                lus.append(len(octets))
            trous = image.copier(x, debut, fin - debut, garder, pause)
            lignes.append(f"{nom} : {sum(lus)} octets copies, {len(trous)} morceaux illisibles")
        x.lines("xbeinfo running")
    session(host, travail, port, wait)
    return lignes


def connexion(host, port, wait, travail):
    """une connexion pour parler au greffon, quel que soit le programme en cours ; rend ce que rend travail"""
    x = zone.XbdmOrdre(host, port, wait)
    try:
        r = travail(x)
    except OSError:
        x.cut()
        raise
    except BaseException:
        x.close()
        raise
    x.close()
    return r


def attendre_manette(host, elf, numero, secondes, port=730, wait=10, dernier=15):
    """relit jusqu'a la fin de l'ordre ; le fil du greffon peut avoir quelques secondes de retard"""
    adresse = symbol(elf, "xpilot_zone")
    time.sleep(secondes)
    fin = time.monotonic() + dernier
    while True:
        z = connexion(host, port, wait, lambda x: zone.lire(x, adresse))
        if z["manette_ordre"] != numero:
            raise Refused("ce n'est pas notre ordre : la console a redemarre ?")
        if z["manette_mode"] in (0, 2):
            return z
        if time.monotonic() > fin:
            raise Refused("le greffon n'a pas fini : relire « etat » dans une minute")
        time.sleep(1.5)


def modules_en_cours(host, port=730, wait=10):
    return connexion(host, port, wait, lambda x: lire_modules(x.lines("modules")))


def texte_lecteurs(z, modules):
    out = []
    for joueur, options, appelant, n in sorted(z["lecteurs"], key=lambda l: -l[3]):
        qui = next((nom for nom, a, b in modules if a <= appelant < b), "?")
        out.append(f"  {n} lectures : joueur 0x{joueur:X}, options 0x{options:X}, par {qui} (0x{appelant:08X})")
    return out


def ecouter(host, elf, secondes, port=730, wait=10):
    numero, z = ordonner(host, elf, zone.ECOUTER, secondes, port, wait)
    bon, t = zone.reponse(z)
    if not bon:
        raise Refused(t)
    z = attendre_manette(host, elf, numero, secondes + 1, port, wait)
    return z["manette_mode"] == 0 and z["manette_fin"] == 1, [
        f"ecoute : {zone.FINS[z['manette_fin']]} ; {zone.MODES_MANETTE[z['manette_mode']]}",
        f"{z['lectures']} lectures, dont {z['absentes']} sans manette"] + texte_lecteurs(z, modules_en_cours(host, port, wait))


def appuyer(host, elf, texte, mesure=None, port=730, wait=10):
    """mesure : dossier ou garder une mesure des images faite en meme temps, sinon None"""
    etapes = pad.lire(texte)
    secondes = pad.duree_ms(etapes) / 1000
    if mesure:
        debut = time.monotonic()
        duree = int(secondes) + 6
        n, z = ordonner(host, elf, zone.MESURER, duree, port, wait)
        bon, t = zone.reponse(z)
        if not bon:
            raise Refused(t)
    adresse = symbol(elf, "xpilot_zone")
    numero, z = connexion(host, port, wait, lambda x: x.ordonner(adresse, zone.APPUYER, pas=etapes))
    bon, t = zone.reponse(z)
    if not bon:
        raise Refused(t)
    z = attendre_manette(host, elf, numero, secondes + .5, port, wait)
    lignes = [f"appuis : {zone.FINS[z['manette_fin']]} ; {zone.MODES_MANETTE[z['manette_mode']]}",
              f"{z['manette_etape']} etapes sur {len(etapes)}, {z['ajouts']} lectures avec un appui, {z['guide']} pendant le Guide"]
    bon = z["manette_mode"] == 0 and z["manette_fin"] == 1 and z["manette_etape"] == len(etapes)
    if mesure:
        time.sleep(max(0, debut + duree + 2 - time.monotonic()))
        z = lire_mesure(host, elf, port, wait)
        if z["mesure"] != n:
            raise Refused("ce n'est pas notre mesure : la console a redemarre ?")
        l = zone.texte(z)
        garder_mesure(z, l, mesure)
        lignes += l
        bon = bon and z["mode"] == 0 and z["fin"] == 1
    return bon, lignes


def en_cours(x):
    """le chemin du programme en cours"""
    nom = re.search(r'name="([^"]+)"', " ".join(x.lines("xbeinfo running")))
    if not nom:
        raise Refused("programme en cours inconnu")
    return nom[1]


def lancer(host, chemin, port=730, wait=10, pause=2, dernier=60, relance=8):
    """un tableau de bord deja ouvert est relance (reveille le greffon quand l'ecran s'est assombri)"""
    meme = []

    if not re.fullmatch(r"\\Device\\Harddisk0\\Partition1(\\[^\\/\"\r\n]+)+\.xex", chemin, re.I) or ".." in chemin:
        raise Refused(f"chemin refuse : {chemin}")

    def demander(x):
        avant = en_cours(x)
        if avant.lower() == chemin.lower():
            if not avant.lower().endswith(TABLEAUX):
                raise Refused("ce programme est deja en cours")
            meme.append(avant)
        if not avant.lower().endswith(TABLEAUX) and not chemin.lower().endswith(TABLEAUX):
            raise Refused(f"un jeu est en cours : {avant}. Rien n'est fait")
        x.s.sendall(f'magicboot title="{chemin}" directory="{chemin.rpartition(chr(92))[0]}"\r\n'.encode("latin-1"))
        try:
            x.expect(x.line(), "200")
        except OSError:
            pass        # la console coupe parfois avant de repondre
        x.cut()

    connexion(host, port, wait, demander)
    if meme:
        time.sleep(relance)     # sinon on verrait encore l'ancien
    debut, vu = time.monotonic(), "aucune reponse"
    while time.monotonic() - debut < dernier:
        time.sleep(pause)
        try:
            vu = connexion(host, port, wait, en_cours)
        except OSError:
            continue
        if vu.lower() == chemin.lower():
            return [f"en cours : {vu}", f"apres {time.monotonic() - debut:.0f} s"]
    raise Refused(f"pas en cours apres {dernier} s ; vu : {vu}")


def capture(host, elf, dossier, port=730, wait=10, pause=1.2, methode=None, bloc=image.BLOC, repos=0):
    """methode « greffon » : il copie l'image ; « console » : « screenshot » de XBDM. Par defaut : le greffon ; jamais la console
    sans le demander, meme s'il refuse (« screenshot » est suspect d'un plantage).
    etapes.txt dit ou la console s'est tue, si elle se tait."""
    adresse = symbol(elf, "xpilot_zone")
    os.makedirs(dossier, exist_ok=True)

    def etape(nom):
        with open(os.path.join(dossier, "etapes.txt"), "a") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {nom}\n")

    def regarder(x):
        etape("connecte")
        z = zone.lire(x, adresse)
        etape(f"zone lue, compteur {z['compteur']}")
        if z["version"] >= 2 and z["mode"] == zone.ECOUTE:
            raise Refused("une mesure est en cours : la capture arreterait le jeu et fausserait le compte")
        titre = en_cours(x)
        if titre.lower().endswith(TABLEAUX):
            raise Refused("pas d'image sur un tableau de bord : Omni360 a fige la console plusieurs fois juste apres (NOTES.md)")
        return z, titre

    def demander(x):
        z, titre = regarder(x)
        etape("screenshot demande")
        debut = time.monotonic()
        ligne, h, brut = ecran.prendre(x)
        duree = time.monotonic() - debut
        etape("image recue")
        ecrire(os.path.join(dossier, "capture.brut"), brut)
        ecrire(os.path.join(dossier, "capture.json"), json.dumps(dict(titre=titre, entete=ligne), indent=1).encode())
        time.sleep(pause)
        return titre, duree, zone.lire(x, adresse)["compteur"] > z["compteur"]

    if methode != "console":
        titre = connexion(host, port, wait, regarder)[1]
        etape("copie du greffon demandee")
        try:
            n, attente = copier_image(host, elf, dossier, port, wait, titre, bloc, repos, etape)
        except (OSError, Refused) as e:
            etape(f"ARRET : {type(e).__name__} {e}")
            raise
        else:
            etape("copie recue")
            bon, lignes = relire_capture(dossier)
            if n > 1:
                lignes.append(f"image en {n} morceaux, pris a des moments differents : exacte seulement si rien ne bougeait")
            return bon, [titre, f"image copiee par le greffon ; le jeu a attendu {attente * 1000:.0f} ms"] + lignes
    titre, duree, vivant = connexion(host, port, wait, demander)
    bon, lignes = relire_capture(dossier)
    return bon, [titre] + [f"recue en {duree:.1f} s"] + lignes + ["greffon : " + ("vivant" if vivant else "compteur arrete ou en retard, relire « etat »")]


def lire_suite(texte):
    """[(action, argument)] ; tout est verifie avant de toucher a la console"""
    actions = []
    for t in (t.strip() for t in texte.split(";")):
        m = re.fullmatch(r"image(?: x([1-9][0-9]?))?|appui (.+)|attendre ([0-9]+(?:\.[0-9]+)?)", t)
        if not m:
            raise Refused(f"suite : action inconnue « {t} »")
        if m[2]:
            pad.lire(m[2])
            actions.append(("appui", m[2]))
        elif m[3]:
            if float(m[3]) > 60:
                raise Refused("suite : attendre 60 s au plus")
            actions.append(("attendre", float(m[3])))
        else:
            actions += [("image", None)] * int(m[1] or 1)
    return actions


def derouler(host, elf, texte, programme, dossier, port=730, wait=10, bloc=image.BLOC, repos=0):
    """la suite, une action apres l'autre ; la premiere anomalie arrete tout"""
    actions = lire_suite(texte)
    os.makedirs(dossier, exist_ok=True)
    lignes = []

    def dire(t):
        lignes.append(f"{time.strftime('%H:%M:%S')} {t}")
        with open(os.path.join(dossier, "suite.txt"), "a") as f:
            f.write(lignes[-1] + "\n")

    for i, (action, argument) in enumerate(actions, 1):
        nom = f"{i}/{len(actions)} {action}" + (f" {argument}" if argument else "")
        dire(nom)
        if action == "attendre":
            time.sleep(argument)
            continue
        try:
            vu = connexion(host, port, wait, en_cours)
            if vu.lower().rpartition("\\")[2] != programme.lower():
                raise Refused(f"programme inattendu : {vu}")
            if action == "appui":
                bon, l = appuyer(host, elf, argument, None, port, wait)
            else:
                bon, l = capture(host, elf, os.path.join(dossier, f"{i:02d}"), port, wait, bloc=bloc, repos=repos)
        except (OSError, Refused) as e:
            dire(f"ARRET a l'action {i} : " + ("la console ne repond pas. Ne pas insister" if isinstance(e, TimeoutError) else str(e)))
            return False, lignes
        dire("  " + " ; ".join(l[1:]))
        if not bon:
            dire(f"ARRET a l'action {i} : resultat anormal")
            return False, lignes
    dire("suite finie")
    return True, lignes


def copier(x, adresse, premiere, rangees, attente=20, bloc=image.BLOC, repos=0, etape=lambda nom: None, limite=LECTURE_MAX_S):
    """une partie de l'image, copiee par le greffon : (zone, octets), ou None s'il manque de memoire"""
    if zone.lire(x, adresse)["version"] < 6:
        raise Refused("copie : cette version du greffon a fige la console, l'installer d'abord avec « remplacer »")
    etape(f"rangee {premiere} : ordre de copie a envoyer")
    numero, z = x.ordonner(adresse, zone.COPIER, premiere << 8 | rangees)
    etape(f"rangee {premiere} : ordre {numero} pris, resultat {z['resultat']}")
    if z["resultat"] == 16:
        return None
    bon, t = zone.reponse(z)
    if not bon:
        raise Refused("copie : " + t)
    fin = time.monotonic() + attente
    while z["copie_ordre"] == numero and z["copie_mode"] == 1:
        if time.monotonic() > fin:
            raise Refused("copie : le greffon n'a pas fini, relire « etat »")
        time.sleep(.2)
        z = zone.lire(x, adresse)
    if z["copie_ordre"] != numero or z["copie_mode"] != zone.COPIE_PRETE:
        raise Refused(f"copie : {zone.FINS_COPIE[z['copie_fin']]} (image 0x{z['copie_image']:08X}, droits 0x{z['copie_droits']:X}) ; {zone.MODES_COPIE[z['copie_mode']]}")
    total = z["copie_octets"]
    etape(f"rangee {premiere} : copie faite, {total} octets a lire a 0x{z['copie_adresse']:08X}, par {bloc}")
    octets, debut = b"", time.monotonic()
    while len(octets) < total:
        if time.monotonic() - debut > limite:
            x.ordonner(adresse, zone.LIBERER)
            raise Refused(f"copie : lecture trop lente, {len(octets)} octets sur {total} en {limite} s")
        octets += x.read(z["copie_adresse"] + len(octets), min(bloc, total - len(octets)))
        etape(f"rangee {premiere} : {len(octets)} octets recus")
        time.sleep(repos)
    apres = zone.lire(x, adresse)
    if apres["copie_ordre"] != numero or apres["copie_mode"] != zone.COPIE_PRETE:
        raise Refused("copie : la memoire a ete rendue pendant la lecture")
    bon, t = zone.reponse(x.ordonner(adresse, zone.LIBERER)[1])
    if not bon:
        raise Refused("copie, memoire a rendre : " + t)
    etape(f"rangee {premiere} : memoire rendue")
    return z, octets


def copier_image(host, elf, dossier, port=730, wait=10, titre="", bloc=image.BLOC, repos=0, etape=lambda nom: None):
    """l'image entiere, en une fois, ou en morceaux si la memoire manque : (nombre de morceaux, le jeu a attendu, en s)"""
    adresse = symbol(elf, "xpilot_zone")
    os.makedirs(dossier, exist_ok=True)

    def tout(x):
        rangees, morceaux, attente, ecarts = 64, [], 0, 0
        premiere = 0
        while True:
            r = copier(x, adresse, premiere, rangees, bloc=bloc, repos=repos, etape=etape)
            if r is None:
                rangees = {64: 12, 12: 6, 6: 3, 3: 1}.get(rangees)
                if not rangees:
                    raise Refused("copie : pas assez de memoire libre, meme par petits morceaux")
                continue
            z, octets = r
            if morceaux and (z["copie_largeur"], z["copie_hauteur"]) != taille:
                raise Refused("copie : l'affichage a change entre deux morceaux")
            taille = z["copie_largeur"], z["copie_hauteur"]
            morceaux.append(octets)
            attente = max(attente, z["copie_duree"] / zone.HZ)
            ecarts += z["copie_ecarts"]
            premiere += z["copie_octets"] // (taille[0] * 128)
            if premiere * 32 >= taille[1]:
                return morceaux, z, attente, ecarts

    morceaux, z, attente, ecarts = connexion(host, port, wait, tout)
    brut = b"".join(morceaux)
    # Comme l'en-tete de XBDM. Couleurs : bits 0-1 et 8-10 de D1GRPH_CONTROL, 32 bits par point, 8 ou 10 bits par couleur
    # (noms publics d'AMD, pas verifie ici pour 10 bits). Autre valeur : format 0, refuse par ecran.py, octets gardes.
    forme = {0x002: 0x18280186, 0x102: 0x182801B6}.get(z["copie_controle"] & 0x703, 0)
    ligne = f"pitch=0x{4 * z['copie_largeur']:x} width=0x{z['copie_colonnes']:x} height=0x{z['copie_hauteur']:x} format=0x{forme:x} framebuffersize=0x{len(brut):x}"
    ecrire(os.path.join(dossier, "capture.brut"), brut)
    ecrire(os.path.join(dossier, "capture.json"), json.dumps(dict(titre=titre, entete=ligne, morceaux=len(morceaux), ecarts=ecarts, zone={c: z[c] for c in zone.CHAMPS4 + ("copie_pages", "copie_essais", "copie_ecarts")}), indent=1).encode())
    return len(morceaux), attente


def relire_capture(dossier, largeur=None):
    """capture.png depuis les octets gardes ; largeur : celle de l'image du jeu, si l'en-tete se trompe"""
    fiche = json.load(open(os.path.join(dossier, "capture.json")))
    ligne, ecarts = fiche["entete"], fiche.get("ecarts", 0)
    brut = open(os.path.join(dossier, "capture.brut"), "rb").read()
    try:
        h = ecran.entete(ligne)
        douteuse = (h["width"], h["height"]) == (640, 480) and not largeur
        if largeur:
            h = ecran.elargir(h, largeur)
        large, haut, points = ecran.decoder(h, brut)
    except Refused as e:
        return False, [ligne, f"pas d'image : {e}", f"octets gardes dans {dossier}"]
    chemin = os.path.join(dossier, f"capture-{largeur}.png" if largeur else "capture.png")
    with open(chemin, "wb") as f:       # se refait toujours depuis capture.brut
        f.write(ecran.png(large, haut, points))
    c = ecran.unie(points)
    lignes = [ligne, f"{chemin} : {large}x{haut}"]
    if c is not None:
        lignes.append(f"IMAGE VIDE : une seule couleur, {c.hex()}")
    if largeur:
        lignes.append(f"IMAGE INCOMPLETE : seulement les {haut} premieres lignes")
    if douteuse:
        lignes.append("IMAGE DOUTEUSE : 640x480 est la taille par defaut du systeme. Portage xSDK ? Essayer --relire avec --largeur 1280")
    if ecarts:
        lignes.append(f"IMAGE DOUTEUSE : elle changeait pendant la lecture ({ecarts} endroits)")
    return c is None and not largeur and not douteuse and not ecarts, lignes


def ordonner(host, elf, ordre, duree_s=0, port=730, wait=10):
    """(numero, zone) apres la reponse du greffon"""
    adresse = symbol(elf, "xpilot_zone")
    return connexion(host, port, wait, lambda x: x.ordonner(adresse, ordre, duree_s))


def lire_mesure(host, elf, port=730, wait=10):
    adresse = symbol(elf, "xpilot_zone")
    z = connexion(host, port, wait, lambda x: zone.lire(x, adresse, complet=True))
    if z["version"] < 2:
        raise Refused("le greffon de l'etape 1 ne mesure rien")
    if z["mode"] == zone.ECOUTE:
        raise Refused("la mesure n'est pas finie : attendre, puis « resultats »")
    return z


# src/present.c de xSDK, commit 9e6de98 (structure « present ») : verifie sur le code de nos portages.
PRESENT_TAILLE, PRESENT_ENVOYEES = 0x28, 0x74


def releve_reference(x, adresse, present):
    """(images du greffon avant, images du jeu, images du greffon apres), lues coup sur coup"""
    a = zone.lire(x, adresse)
    if a["mode"] != zone.ECOUTE:
        raise Refused("la mesure n'est plus en cours")
    if struct.unpack(">2I", x.read(present + PRESENT_TAILLE, 8)) != (1280, 720):
        raise Refused("ce jeu n'est pas celui de l'ELF de reference")
    n = struct.unpack(">I", x.read(present + PRESENT_ENVOYEES, 4))[0]
    return a["images"], n, zone.lire(x, adresse)["images"]


def comparer_reference(r1, r2):
    """(egal, texte) : la hausse du compteur du jeu tient-elle entre nos lectures ?"""
    (a1, n1, b1), (a2, n2, b2) = r1, r2
    jeu, bas, haut = n2 - n1, a2 - b1, b2 - a1
    egal = bas - 1 <= jeu <= haut + 1       # une image peut etre comptee par l'un et pas encore par l'autre
    return egal, f"reference : le jeu a compte {jeu} images, le greffon entre {bas} et {haut} : " + ("conforme" if egal else "DIFFERENT")


def mesurer(host, elf, secondes, dossier, reference=None, port=730, wait=10, dire=print, marge=3, moments=None):
    """ordre, silence pendant la mesure, puis resultats ; reference : ELF d'un portage xSDK en cours"""
    if not 1 <= secondes <= 600:
        raise Refused("duree de 1 a 600 s")
    if reference and secondes < 20:
        raise Refused("avec une reference : au moins 20 s")
    adresse, present = symbol(elf, "xpilot_zone"), reference and symbol(reference, "present")
    debut = time.monotonic()
    numero, z = ordonner(host, elf, zone.MESURER, secondes, port, wait)
    bon, t = zone.reponse(z)
    if not bon:
        raise Refused(t)
    dire(f"mesure {numero} commencee, {secondes} s ; elle se retire seule a la fin")
    attendre = lambda s: time.sleep(max(0, debut + s - time.monotonic()))
    points = []
    if reference:
        for moment in moments or (3, secondes - 5):
            attendre(moment)
            points.append(connexion(host, port, wait, lambda x: releve_reference(x, adresse, present)))
    attendre(secondes + marge)
    z = lire_mesure(host, elf, port, wait)
    if z["mesure"] != numero:
        raise Refused("ce n'est pas notre mesure : la console a redemarre ?")
    lignes = zone.texte(z)
    egal = True
    if points:
        egal, t = comparer_reference(*points)
        lignes.append(t)
    garder_mesure(z, lignes, dossier)
    return z["fin"] == 1 and z["mode"] == 0 and z["images"] >= 2 and egal, lignes


def garder_mesure(z, lignes, dossier):
    os.makedirs(dossier)
    ecrire(os.path.join(dossier, "zone.bin"), z["brut"])
    with open(os.path.join(dossier, "mesure.json"), "x") as f:
        json.dump(zone.calculer(z), f, indent=1)
    with open(os.path.join(dossier, "mesure.txt"), "x") as f:
        f.write("\n".join(lignes) + "\n")


def comparer_horloge(host, elf, secondes, port=730, wait=10):
    """(bon, lignes) : l'horloge de la console contre celle du PC, deux connexions"""
    adresse = symbol(elf, "xpilot_zone")
    def lire():
        def travail(x):
            avant = time.monotonic(); z = zone.lire(x, adresse); return (avant + time.monotonic()) / 2, z
        t, z = connexion(host, port, wait, travail)
        if z["version"] < 2 or z["etat"] == 0:
            raise Refused("greffon trop ancien ou pas encore pret")
        return t, z["horloge"], z["compteur"]
    t1, h1, c1 = lire()
    time.sleep(secondes)
    t2, h2, c2 = lire()
    if c2 <= c1:
        raise Refused("la console a redemarre entre les deux lectures")
    hz = (h2 - h1) / (t2 - t1)
    ecart, flou = 100 * (hz / zone.HZ - 1), 100 * .15 / (t2 - t1)      # le greffon note son horloge dix fois par seconde
    return abs(ecart) <= .1 + flou, [f"horloge : {hz:.0f} Hz sur {t2 - t1:.0f} s, ecart {ecart:+.3f} % (precision {flou:.3f} %)"]


NOM, EN_COURS = "xpilot360.xex", "envoi-en-cours"


def somme(octets):
    return hashlib.sha256(octets).hexdigest()


def versions_connues():
    """{somme: (xex, elf)} : tout ce que l'outil a deja envoye, avec son ELF"""
    out = {}
    for f in sorted(glob.glob(os.path.join(SAUVEGARDES, "*", NOM))):
        elf = f[:-3] + "elf"
        if os.path.exists(elf):
            d = open(f, "rb").read()
            out[somme(d)] = d, open(elf, "rb").read()
    return out


def remplacer(host, xex, elf, connus, dossier, port=730, wait=10, pause=.5, dire=print, repris=False):
    """ecrit xex par-dessus le greffon installe : la console refuse de renommer. L'ancien est sur le PC, dans connus.
    repris : un envoi precedent a ete coupe, le fichier de la console peut etre incomplet"""
    def travail(x):
        time.sleep(pause)
        ini = x.getfile(LAUNCH_INI)
        if not re.search(rb"(?mi)^" + re.escape(LIGNE) + rb"[ \t]*\r?$", ini):
            raise Refused("launch.ini ne charge pas notre greffon : rien n'est fait")
        time.sleep(pause)
        chemin = DOSSIER + "\\" + NOM
        ancien = x.getfile(chemin)
        if ancien != xex and somme(ancien) not in connus and not repris:
            raise Refused(f"{NOM} de la console n'a pas ete envoye par l'outil : rien n'est fait")
        os.makedirs(dossier)
        ecrire(os.path.join(dossier, "launch.ini"), ini)
        if ancien != xex:
            ecrire(os.path.join(dossier, "remplace.xex"), ancien)
            ecrire(os.path.join(dossier, EN_COURS), somme(xex).encode())
            dire("envoi en cours. Si l'outil s'arrete ici, NE PAS redemarrer sans la cle USB ; relancer la meme commande")
            time.sleep(pause)
            try:
                x.sendfile(chemin, xex)
            except Refused as e:
                time.sleep(pause)
                if x.getfile(chemin) != ancien:
                    time.sleep(pause)
                    x.sendfile(chemin, ancien)
                if somme(ancien) in connus:
                    os.remove(os.path.join(dossier, EN_COURS))
                raise Refused(f"{e} ; l'ancien fichier est en place et relu")
        dire(f"{NOM} : la bonne version, relue")
        ecrire(os.path.join(dossier, NOM), xex)
        ecrire(os.path.join(dossier, "xpilot360.elf"), elf)
    session(host, travail, port, wait)


def envois_coupes():
    return glob.glob(os.path.join(SAUVEGARDES, "*", EN_COURS))


def remplacer_ini(x, neuf, ancien, dire):
    dire("launch.ini : remplacement en cours. Si l'outil s'arrete ici, NE PAS redemarrer sans la cle USB")
    try:
        x.sendfile(LAUNCH_INI, neuf)
    except Refused:
        x.sendfile(LAUNCH_INI, ancien)
        raise Refused("launch.ini mal ecrit ; l'ancien est remis et relu")
    dire("launch.ini : ecrit et relu, identique")


def installer(host, xex, connu, dossier, port=730, wait=10, pause=.5, dire=print):
    def travail(x):
        time.sleep(pause)
        ini = x.getfile(LAUNCH_INI)
        if ini != connu:
            raise Refused("launch.ini a change depuis le dernier releve : rien n'est fait")
        neuf = avec_greffon(ini)
        time.sleep(pause)
        if any(re.match(r'name="xpilot360"', l, re.I) for l in x.lines(f'dirlist name="{DISQUE}\\"')):
            raise Refused("Hdd1\\xpilot360 existe deja : rien n'est fait")
        os.makedirs(dossier)
        ecrire(os.path.join(dossier, "launch.avant.ini"), ini)
        ecrire(os.path.join(dossier, "launch.apres.ini"), neuf)
        ecrire(os.path.join(dossier, "xpilot360.xex"), xex)
        time.sleep(pause)
        x.mkdir(DOSSIER)
        time.sleep(pause)
        x.sendfile(DOSSIER + "\\xpilot360.xex", xex)
        dire("xpilot360.xex : envoye et relu, identique")
        time.sleep(pause)
        remplacer_ini(x, neuf, ini, dire)
    session(host, travail, port, wait)


def retirer(host, avant, apres, port=730, wait=10, pause=.5, dire=print):
    def travail(x):
        time.sleep(pause)
        ini = x.getfile(LAUNCH_INI)
        if ini == avant:
            dire("launch.ini est deja celui d'avant"); return
        if ini != apres:
            raise Refused("launch.ini n'est pas celui que l'outil a ecrit : rien n'est fait")
        time.sleep(pause)
        remplacer_ini(x, avant, apres, dire)
    session(host, travail, port, wait)


def compte_rendu_releve(nom, modules, ini, debut, fin):
    """(libre, lignes)"""
    m = lire_modules(modules)
    genes = [n for n, a, b in m if a < fin and debut < b]
    lignes = [f"en cours : {nom}", f"launch.ini : {len(ini)} octets", f"{len(m)} modules :"]
    lignes += [f"  0x{a:08X} a 0x{b:08X}  {n}" for n, a, b in m]
    lignes.append(f"place du greffon, 0x{debut:08X} a 0x{fin:08X} : " + ("PRISE par " + ", ".join(genes) if genes else "aucun module dessus"))
    return not genes, lignes


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=("etat", "noyau", "systeme", "releve", "installer", "retirer", "remplacer", "verifier", "mesurer", "resultats", "arreter", "horloge", "verifier-manette", "ecouter", "appuyer", "capture", "lancer", "suite"))
    p.add_argument("--relire")
    p.add_argument("--par", choices=("greffon", "console"))
    p.add_argument("--largeur", type=int)
    p.add_argument("--programme")
    p.add_argument("--bloc", type=int, default=64, choices=(4, 8, 16, 32, 64))
    p.add_argument("--pause", type=int, default=0, choices=range(0, 201), metavar="0-200")
    p.add_argument("suite", nargs="?")
    p.add_argument("--mesure", action="store_true")
    p.add_argument("--elf")
    p.add_argument("--xex", default=XEX)
    p.add_argument("--journal", action="store_true")
    p.add_argument("--secondes", type=int)
    p.add_argument("--reference")
    p.add_argument("--retour", action="store_true")
    a = p.parse_args()
    if a.largeur and not a.relire:
        sys.exit("ARRET : --largeur va avec --relire")
    if a.relire:
        if a.action != "capture":
            sys.exit("ARRET : --relire va avec « capture »")
        try:
            bon, lignes = relire_capture(a.relire, a.largeur)
        except (OSError, ValueError, KeyError, Refused) as e:
            sys.exit(f"ARRET : {e}")
        print("\n".join(lignes))
        sys.exit(0 if bon else 1)
    host = os.environ.get("XBOX_HOST")
    if not host:
        sys.exit("ARRET : donner l'adresse de la console dans XBOX_HOST")
    maintenant = time.strftime("%Y%m%d-%H%M%S")
    installe = lambda: a.elf or chemin_dernier("xpilot360.elf")
    essai = os.path.join(RACINE, "essais", maintenant)
    try:
        if (a.action in ("appuyer", "lancer", "suite")) != (a.suite is not None):
            raise Refused("« appuyer » et « suite » demandent une suite, « lancer » un chemin, et eux seuls")
        if (a.action == "suite") != (a.programme is not None):
            raise Refused("« suite » demande --programme, et elle seule")
        if a.action == "verifier-manette":
            bon, t = zone.reponse(ordonner(host, installe(), zone.VERIFIER_MANETTE)[1])
            lignes = ["manette : " + t]
        elif a.action == "ecouter":
            bon, lignes = ecouter(host, installe(), a.secondes or 10)
        elif a.action == "appuyer":
            bon, lignes = appuyer(host, installe(), a.suite, essai if a.mesure else None)
        elif a.action == "lancer":
            bon, lignes = True, lancer(host, a.suite)
        elif a.action == "capture":
            bon, lignes = capture(host, installe(), essai, methode=a.par, bloc=a.bloc * 1024, repos=a.pause / 1000)
        elif a.action == "suite":
            bon, lignes = derouler(host, installe(), a.suite, a.programme, essai, bloc=a.bloc * 1024, repos=a.pause / 1000)
        elif a.action in ("verifier", "arreter"):
            bon, t = zone.reponse(ordonner(host, installe(), zone.VERIFIER if a.action == "verifier" else zone.REPOS)[1])
            lignes = [("instructions du noyau : " if a.action == "verifier" else "arret : ") + t]
        elif a.action == "mesurer":
            bon, lignes = mesurer(host, installe(), a.secondes or 60, essai, a.reference)
        elif a.action == "resultats":
            z = lire_mesure(host, installe())
            bon, lignes = z["mode"] == 0, zone.texte(z)
            garder_mesure(z, lignes, essai)
        elif a.action == "horloge":
            bon, lignes = comparer_horloge(host, installe(), a.secondes or 300)
        elif a.action == "remplacer":
            connus = versions_connues()
            if a.retour:
                if ETAPE1_XEX not in connus:
                    raise Refused("greffon de l'etape 1 absent de sauvegardes/")
                xex, elf = connus[ETAPE1_XEX]
            else:
                xex, elf = open(a.xex, "rb").read(), open(a.xex[:-3] + "elf", "rb").read()
                sys.path.insert(0, os.path.join(RACINE, "outils"))
                import verifier_xex
                try:
                    verifier_xex.verifier(xex, elf, 0x91440000, 0x91680000)
                except verifier_xex.Mauvais as e:
                    raise Refused(f"{a.xex} : {e}")
            coupes = envois_coupes()
            remplacer(host, xex, elf, connus, os.path.join(SAUVEGARDES, maintenant), repris=bool(coupes))
            for f in coupes + envois_coupes():
                if os.path.exists(f):
                    os.remove(f)
            bon, lignes = True, ["en place ; charge au prochain demarrage"]
        elif a.action == "etat":
            textes = [] if a.journal else None
            bon, lignes = compte_rendu(*etat(host, installe(), textes=textes))
            lignes += textes or []
        elif a.action == "noyau":
            dossier = os.path.join(SAUVEGARDES, maintenant)
            noyau(host, dossier)
            bon, lignes = True, [f"code du noyau copie dans {dossier}", f"a faire ensuite, sur PC : outils/noyau.py {dossier}"]
        elif a.action == "systeme":
            dossier = os.path.join(SAUVEGARDES, maintenant)
            bon, lignes = True, systeme(host, dossier) + [f"a faire ensuite, sur PC : outils/manette.py {dossier}"]
        elif a.action == "installer":
            installer(host, open(a.xex, "rb").read(), dernier("launch.ini"), os.path.join(SAUVEGARDES, maintenant))
            bon, lignes = True, ["installe ; charge au prochain demarrage"]
        elif a.action == "retirer":
            retirer(host, dernier("launch.avant.ini"), dernier("launch.apres.ini"))
            bon, lignes = True, ["launch.ini d'avant l'installation en place"]
        else:
            ou = place(a.xex)
            dossier = os.path.join(SAUVEGARDES, maintenant)
            bon, lignes = compte_rendu_releve(*releve(host, dossier), *ou)
    except TimeoutError:
        sys.exit("ARRET : la console ne repond pas. Ne pas insister")
    except (OSError, Refused) as e:
        sys.exit(f"ARRET : {e}")
    print("\n".join(lignes))
    sys.exit(0 if bon else 1)


if __name__ == "__main__":
    main()
