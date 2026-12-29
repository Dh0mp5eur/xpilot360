"""Une image de l'ecran par la commande « screenshot » de XBDM : reception, remise en ordre, PNG. Sans bibliotheque.

Le rangement en carreaux est repris de un de nos anciens essais, qui a deja rendu une image d'Aurora.
Un format inconnu n'est jamais devine : les octets recus sont gardes, et « capture --relire » les reprend plus tard.
"""
import re, struct, zlib
from xbdm import Refused

TAILLE_MAX = 32 << 20
COTE_MAX = 4096
CARREAUX = 0x100                # ce bit du format : image rangee en carreaux
F_8888, F_2101010 = (6,), (7, 54)       # les 6 bits bas du format
MOT_INVERSE = 2                 # bits 6 et 7 : octets inverses par mots de 32 bits


def entete(ligne):
    h = {k.lower(): int(v, 0) for k, v in re.findall(r"(\w+)=(0x[0-9a-fA-F]+|[0-9]+)\b", ligne)}
    manque = [k for k in ("pitch", "width", "height", "format", "framebuffersize") if k not in h]
    if manque:
        raise Refused(f"en-tete de capture sans {', '.join(manque)} : {ligne[:200]}")
    if not 0 < h["framebuffersize"] <= TAILLE_MAX:
        raise Refused(f"taille de capture impossible : {h['framebuffersize']} octets")
    return h


def prendre(x):
    """(la ligne d'en-tete, ses nombres, les octets). Le programme en cours s'arrete environ 0,2 s."""
    x.ask("screenshot", "203")
    try:
        ligne = x.line()
        h = entete(ligne)
    except Refused:
        x.cut()         # les octets arriveraient quand meme
        raise
    return ligne, h, x.exactly(h["framebuffersize"])


def elargir(h, largeur):
    """l'en-tete corrige pour une image en carreaux plus large que celle annoncee : autant de lignes que recu"""
    if not h["format"] & CARREAUX or largeur % 32 or not h["width"] < largeur <= COTE_MAX:
        raise Refused(f"largeur impossible : {largeur}")
    return {**h, "width": largeur, "pitch": 4 * largeur, "height": h["framebuffersize"] // (largeur // 32 * 4096) * 32}


def ranger(h, brut):
    """les lignes de l'image, 4 octets par point, une fois les carreaux defaits"""
    large, haut, pas = h["width"], h["height"], h["pitch"]
    if not (0 < large <= COTE_MAX and 0 < haut <= COTE_MAX and pas % 4 == 0 and pas >= 4 * large):
        raise Refused(f"dimensions impossibles : {large}x{haut}, ligne de {pas} octets")
    if not h["format"] & CARREAUX:
        if len(brut) < pas * haut:
            raise Refused("moins d'octets que l'image n'en demande")
        return [brut[y * pas:y * pas + 4 * large] for y in range(haut)]
    blocs = (pas // 4 + 31) // 32
    if len(brut) < blocs * ((haut + 31) // 32) * 4096:
        raise Refused("moins d'octets que l'image n'en demande")
    lignes = []
    for y in range(haut):
        morceaux = []
        for x in range(0, large, 4):    # 4 points de suite se touchent toujours
            o = ((x >> 5) + (y >> 5) * blocs) << 9
            petit = ((x & 7) + ((y & 6) << 2)) << 2
            o += ((petit & ~15) << 1) + ((y & 8) << 5) + ((y & 1) << 4)
            o = ((o & ~0x1FF) << 3) + ((o & 0x1C0) << 2) + (o & 0x3F) + ((y & 16) << 7) + (((((y & 8) >> 2) + (x >> 3)) & 3) << 6)
            morceaux.append(brut[o:o + 16])
        lignes.append(b"".join(morceaux)[:4 * large])
    return lignes


def decoder(h, brut):
    """(largeur, hauteur, lignes en rouge, vert, bleu)"""
    genre, octets = h["format"] & 0x3F, h["format"] >> 6 & 3
    if genre not in F_8888 + F_2101010 or octets not in (0, MOT_INVERSE):
        raise Refused(f"format d'image inconnu : 0x{h['format']:08X}")
    sortie = []
    for l in ranger(h, brut):
        rvb = bytearray(len(l) // 4 * 3)
        if genre in F_8888:
            for c, ou in enumerate((2, 1, 0) if octets else (1, 2, 3)):
                rvb[c::3] = l[ou::4]
        else:
            mots = struct.unpack(f"{'<' if octets else '>'}{len(l) // 4}I", l)
            for c, bas in enumerate((22, 12, 2)):
                rvb[c::3] = bytes([m >> bas & 255 for m in mots])
        sortie.append(bytes(rvb))
    large, haut = h["width"], h["height"]
    vraie = haut * 16 // 9 & ~1         # 864x480 : les derniers points de chaque ligne ne sont pas a l'ecran
    if 0 < large - vraie < 32:
        large, sortie = vraie, [l[:3 * vraie] for l in sortie]
    return large, haut, sortie


def unie(lignes):
    """la couleur si tous les points ont la meme, sinon None"""
    c = lignes[0][:3]
    return c if all(l == c * (len(l) // 3) for l in lignes) else None


def png(large, haut, lignes):
    def bloc(nom, d):
        return struct.pack(">I", len(d)) + nom + d + struct.pack(">I", zlib.crc32(nom + d))
    return (b"\x89PNG\r\n\x1a\n" + bloc(b"IHDR", struct.pack(">2I5B", large, haut, 8, 2, 0, 0, 0))
            + bloc(b"IDAT", zlib.compress(b"".join(b"\0" + l for l in lignes), 6)) + bloc(b"IEND", b""))
