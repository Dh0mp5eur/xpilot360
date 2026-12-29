"""La zone du greffon (greffon/xpilot.h), versions 1 a 7 : lecture, ordres, et calculs de la mesure."""
import struct, time
from xbdm import Refused, Xbdm

SIGNATURE = b"XPILOT1\0"
DEBUT = struct.Struct(">8s6Ii")                 # commun a toutes les versions
CHAMPS = ("signature", "version", "taille", "etat", "palier", "compteur", "echecs", "erreur_fichier")
SUITE = struct.Struct(">4IB3x5IIQ4I2Q4I")       # version 2, de 36 a 136
CHAMPS2 = ("ordre", "ordre_duree_s", "ordre_inverse", "ordre_duree_inverse", "ordre_numero", "ordre_fait", "resultat",
           "detail0", "detail1", "detail2", "mode", "horloge", "mesure", "fin", "images", "nb_lignes", "premiere", "derniere",
           "ecart_max", "autres", "tour_max", "retards")
ORDRE, NUMERO, TETE = 36, 52, 136
LIGNES, HEURES, HZ = 601, 1024, 49875000
FIN2 = TETE + 8 * LIGNES + 4 * HEURES
MANETTE = struct.Struct(">8I")                  # version 3, apres la version 2
CHAMPS3 = ("manette_mode", "manette_ordre", "manette_fin", "manette_etape", "lectures", "ajouts", "absentes", "guide")
LECTEURS, PAS = 16, 32
ADRESSE_PAS = FIN2 + MANETTE.size + 16 * LECTEURS
TAILLES = {1: DEBUT.size, 2: FIN2, 3: ADRESSE_PAS + 16 * PAS}
COPIE = struct.Struct(">14I")                   # version 4, apres la version 3
CHAMPS4 = ("copie_mode", "copie_ordre", "copie_fin", "copie_adresse", "copie_octets", "copie_premiere", "copie_largeur",
           "copie_hauteur", "copie_colonnes", "copie_controle", "copie_image", "copie_droits", "copie_duree", "copie_vue")
TAILLES[4] = TAILLES[5] = TAILLES[3] + COPIE.size      # version 5 : seul copie_vue, vide avant, a change
TAILLES[6] = TAILLES[5] + 16
TAILLES[7] = TAILLES[6] + 8
assert DEBUT.size == ORDRE and ORDRE + SUITE.size == TETE

ETATS = {0: "attend avant de commencer (15 s)", 1: "en cours", 2: "en cours, demarrage juge reussi"}
PALIERS = {0: "minimal", 1: "normal"}
REPOS, VERIFIER, MESURER, VERIFIER_MANETTE, ECOUTER, APPUYER, COPIER, LIBERER = range(1, 9)
COPIE_PRETE = 3
MODES_COPIE = {0: "aucune", 1: "attend une image du jeu", 2: "RETRAIT EN ECHEC : redemarrer la console", 3: "prete, garde de la memoire"}
MODES_MANETTE = {0: "repos, rien de detourne", 1: "ecoute en cours", 2: "RETRAIT EN ECHEC : redemarrer la console", 3: "appuis en cours"}
ECOUTE = 1
MODES = {0: "repos, rien d'inscrit", 1: "mesure en cours", 2: "RETRAIT EN ECHEC : redemarrer la console"}
FINS = {0: "pas finie", 1: "duree atteinte", 2: "arretee par le PC", 3: "interrompue : le programme a change", 4: "delai depasse : le programme ne lit pas assez la manette"}
FINS_COPIE = {**FINS, 1: "faite", 4: "delai depasse : pas d'image du jeu en 3 s, ou copie trop lente", 5: "image introuvable en memoire"}
RESULTATS = {1: "accepte", 2: "refus : ordre mal forme", 3: "refus : demarrage minimal", 4: "refus : un ordre du meme genre est en cours",
             5: "refus : autre version du noyau", 6: "refus : fonction du noyau pas a sa place", 7: "refus : instruction inattendue",
             8: "refus : aucun programme en cours", 9: "refus : jeu de la premiere Xbox", 10: "refus : retrait en echec, redemarrer la console",
             11: "refus : le noyau n'a pas pris l'inscription",
             12: "refus : pas de vraie manette allumee en joueur 1", 13: "refus : la place du relais n'est pas vide",
             14: "refus : le relais n'a pas les droits de la fonction", 15: "refus : XAM relu different apres l'ecriture",
             16: "refus : pas assez de memoire libre", 17: "refus : affichage inattendu"}


def decoder(b):
    """les champs ; b : au moins le debut, et la tete entiere pour la version 2"""
    z = dict(zip(CHAMPS, DEBUT.unpack_from(b)))
    if len(b) >= TETE:
        z.update(zip(CHAMPS2, SUITE.unpack_from(b, ORDRE)))
    return z


def lire(x, adresse, complet=False):
    z = decoder(x.read(adresse, DEBUT.size))
    if z["signature"] != SIGNATURE:
        raise Refused(f"greffon absent a 0x{adresse:08X}, ou autre version que cet ELF (signature {z['signature']!r})")
    if TAILLES.get(z["version"]) != z["taille"]:
        raise Refused(f"version {z['version']} ({z['taille']} octets) sur la console, inconnue ici")
    if z["etat"] not in ETATS or z["palier"] not in PALIERS:
        raise Refused(f"zone incoherente : etat {z['etat']}, palier {z['palier']}")
    if z["version"] == 1:
        return z
    b = x.read(adresse, z["taille"] if complet else TETE)
    z = decoder(b)
    if z["mode"] not in MODES or z["fin"] not in FINS or z["nb_lignes"] > LIGNES:
        raise Refused(f"zone incoherente : mode {z['mode']}, fin {z['fin']}, {z['nb_lignes']} lignes")
    if z["version"] >= 3:
        m = x.read(adresse + FIN2, ADRESSE_PAS - FIN2) if not complet else b[FIN2:ADRESSE_PAS]
        z.update(zip(CHAMPS3, MANETTE.unpack_from(m)))
        z["lecteurs"] = [l for l in struct.iter_unpack(">4I", m[MANETTE.size:]) if l[3]]
        if z["manette_mode"] not in MODES_MANETTE or z["manette_fin"] not in FINS or z["manette_etape"] > PAS:
            raise Refused("zone incoherente : partie manette")
    if z["version"] >= 4:
        z.update(zip(CHAMPS4, COPIE.unpack(b[TAILLES[3]:TAILLES[4]] if complet else x.read(adresse + TAILLES[3], COPIE.size))))
        if z["version"] >= 6:
            z["copie_pages"] = struct.unpack(">4I", b[TAILLES[5]:TAILLES[6]] if complet else x.read(adresse + TAILLES[5], 16))
        z["copie_essais"], z["copie_ecarts"] = 1, 0
        if z["version"] >= 7:
            z["copie_essais"], z["copie_ecarts"] = struct.unpack(">2I", b[TAILLES[6]:] if complet else x.read(adresse + TAILLES[6], 8))
        if z["copie_mode"] not in MODES_COPIE or z["copie_fin"] not in FINS_COPIE:
            raise Refused("zone incoherente : partie copie")
    if complet:
        z["brut"] = b
        z["lignes"] = [struct.unpack_from(">2I", b, TETE + 8 * i) for i in range(z["nb_lignes"])]
        h = struct.unpack_from(f">{HEURES}I", b, TETE + 8 * LIGNES)
        z["heures"] = [h[i % HEURES] for i in range(max(0, z["images"] - HEURES), z["images"])]
    return z


class XbdmOrdre(Xbdm):
    """la seule ecriture en memoire de tout l'outil : le bloc d'ordre de la zone, et les etapes d'une suite d'appuis"""
    def _setmem(self, adresse, octets):
        r = self.ask(f"setmem addr=0x{adresse:08X} data={octets.hex()}", "200")
        if f"set {len(octets)} bytes" not in r:
            raise Refused("ecriture incomplete : " + r)

    def ordonner(self, adresse, ordre, duree_s=0, attente=30, pas=()):
        """ecrit l'ordre, le relit, le valide par un seul octet, attend la reponse ; rend (numero, zone)"""
        z = lire(self, adresse)
        if z["version"] < 2:
            raise Refused("le greffon de l'etape 1 ne prend pas d'ordre")
        if z["etat"] == 0:
            raise Refused("le greffon attend encore : reessayer dans 20 s")
        if z["ordre_numero"] != z["ordre_fait"]:
            raise Refused("un ordre precedent attend encore sa reponse : reessayer dans une minute")
        if ordre >= VERIFIER_MANETTE and z["version"] < 3:
            raise Refused("ce greffon n'a pas la partie manette : l'installer avec « remplacer »")
        if ordre >= COPIER and z["version"] < 4:
            raise Refused("ce greffon ne sait pas copier l'image : l'installer avec « remplacer »")
        if pas:
            if z["manette_mode"]:
                raise Refused("manette : " + MODES_MANETTE[z["manette_mode"]])
            suite, duree_s = b"".join(pas), len(pas)
            for i in range(0, len(suite), 64):
                self._setmem(adresse + ADRESSE_PAS + i, suite[i:i + 64])
            if self.read(adresse + ADRESSE_PAS, len(suite)) != suite:
                raise Refused("relecture differente : rien ne se passe")
        corps = struct.pack(">4I", ordre, duree_s, ~ordre & 0xFFFFFFFF, ~duree_s & 0xFFFFFFFF)
        self._setmem(adresse + ORDRE, corps)
        if self.read(adresse + ORDRE, len(corps)) != corps:
            raise Refused("relecture differente : ordre pas valide, rien ne se passe")
        numero = z["ordre_fait"] % 255 + 1
        self._setmem(adresse + NUMERO, bytes([numero]))
        fin = time.monotonic() + attente
        while time.monotonic() < fin:
            time.sleep(.3)
            z = lire(self, adresse)
            if z["ordre_fait"] == numero:
                return numero, z
        raise Refused(f"pas de reponse du greffon en {attente} s : l'ordre peut encore etre pris en retard. Relire « etat » dans une minute")


def reponse(z):
    """(accepte, texte)"""
    t = RESULTATS.get(z["resultat"], f"resultat inconnu {z['resultat']}")
    if z["resultat"] in (5, 6, 7, 11, 13, 14, 15, 17):
        t += " (0x{detail0:08X} : lu 0x{detail1:08X}, attendu 0x{detail2:08X})".format(**z)
    return z["resultat"] == 1, t


def calculer(z):
    """la mesure, en nombres ; les flottants ne servent qu'ici, sur le PC"""
    r = dict(images=z["images"], fin=z["fin"], autres=z["autres"], moyenne=None, duree_s=0., ecart_max_ms=z["ecart_max"] * 1000 / HZ,
             pire_seconde=None, secondes=[], retard=0, detaillees=0, ecart_courant_ms=None)
    duree = z["derniere"] - z["premiere"]
    if z["images"] >= 2 and duree > 0:
        r["duree_s"] = duree / HZ
        r["moyenne"] = (z["images"] - 1) * HZ / duree
    for (h0, n0), (h1, n1) in zip(z["lignes"], z["lignes"][1:]):
        r["secondes"].append((n1 - n0) * HZ / ((h1 - h0) & 0xFFFFFFFF or 1))
    if r["secondes"]:
        r["pire_seconde"] = min(r["secondes"])
    ecarts = [(b - a) & 0xFFFFFFFF for a, b in zip(z["heures"], z["heures"][1:])]
    if ecarts:
        courant = sorted(ecarts)[len(ecarts) // 2]
        r.update(detaillees=len(ecarts), ecart_courant_ms=courant * 1000 / HZ, retard=sum(2 * e > 3 * courant for e in ecarts))
    return r


def texte(z):
    """le compte rendu de la derniere mesure"""
    if not z["mesure"]:
        return ["aucune mesure depuis le demarrage"]
    r = calculer(z)
    l = [f"mesure {z['mesure']} : {FINS[z['fin']]}", "greffon : " + MODES[z["mode"]], f"images : {r['images']} en {r['duree_s']:.2f} s"]
    if r["moyenne"] is None:
        return l + ["pas assez d'images pour une moyenne"]
    l.append(f"moyenne : {r['moyenne']:.2f} images par seconde")
    if r["pire_seconde"] is not None:
        l.append(f"pire seconde : {r['pire_seconde']:.1f} (a une image pres)")
    l.append(f"plus long ecart entre deux images : {r['ecart_max_ms']:.1f} ms")
    if r["detaillees"]:
        l.append(f"sur les {r['detaillees']} derniers ecarts : {r['ecart_courant_ms']:.2f} ms en general, {r['retard']} images en retard")
    return l
