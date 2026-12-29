"""Copie en lecture seule du code d'un module charge : l'en-tete PE, puis les sections que le module n'ecrit pas."""
import struct, time
from xbdm import Refused

BLOC = 0x10000
TROUS_MAX = 16
TOTAL_MAX = 8 << 20
ECRITURE = 0x80000000


def sections(entete, taille):
    """[(nom, decalage, longueur, droits)] ; l'en-tete PE est petit-boutiste, meme sur la Xbox 360"""
    try:
        pe = struct.unpack_from("<I", entete, 0x3C)[0]
        if entete[:2] != b"MZ" or entete[pe:pe + 4] != b"PE\0\0":
            raise Refused("en-tete du module non reconnu : rien d'autre n'est lu")
        nombre, optionnel = struct.unpack_from("<H", entete, pe + 6)[0], struct.unpack_from("<H", entete, pe + 20)[0]
        out = []
        for i in range(nombre):
            o = pe + 24 + optionnel + 40 * i
            nom, long, ou = struct.unpack_from("<8sII", entete, o)
            out.append((nom.rstrip(b"\0").decode("latin-1"), ou, long, struct.unpack_from("<I", entete, o + 36)[0]))
    except struct.error:
        raise Refused("en-tete du module trop court : rien d'autre n'est lu")
    if not out or any(ou + long > taille for _, ou, long, _ in out):
        raise Refused("sections du module impossibles : rien d'autre n'est lu")
    return out


def copier(x, base, taille, garder, pause=.02):
    """garder(adresse, octets) pour chaque morceau d'un seul tenant ; rend les adresses illisibles"""
    entete = x.read(base, 0x1000)
    garder(base, entete)
    a_lire = [(ou, long) for _, ou, long, droits in sections(entete, taille) if not droits & ECRITURE]
    if sum(long for _, long in a_lire) > TOTAL_MAX:
        raise Refused("module trop gros : rien d'autre n'est lu")
    trous = []
    for ou, long in a_lire:
        debut, octets = base + ou, b""
        for a in range(base + ou, base + ou + long, BLOC):
            time.sleep(pause)
            try:
                octets += x.read(a, min(BLOC, base + ou + long - a))
            except Refused:
                trous.append(a)
                if octets:
                    garder(debut, octets)
                debut, octets = a + BLOC, b""
                if len(trous) > TROUS_MAX:
                    raise Refused("trop de memoire illisible : arret")
        if octets:
            garder(debut, octets)
    return trous
