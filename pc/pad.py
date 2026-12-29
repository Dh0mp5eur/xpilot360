"""Une suite d'appuis en texte : « a:120 rien:300 droite:120 »."""
import struct
from xbdm import Refused

BOUTONS = dict(haut=1, bas=2, gauche=4, droite=8, start=0x10, back=0x20, l3=0x40, r3=0x80, lb=0x100, rb=0x200,
               a=0x1000, b=0x2000, x=0x4000, y=0x8000, rien=0)
AXES = ("lt", "rt", "lx", "ly", "rx", "ry")
ETAPES, ETAPE_MAX_MS, SUITE_MAX_MS = 32, 10000, 60000


def lire(texte):
    """[16 octets par etape] ; une etape : <noms joints par +>:<ms> ; lt= rt= de 0 a 255, lx= ly= rx= ry= de -32768 a 32767"""
    out, total = [], 0
    for mot in texte.split():
        noms, _, ms = mot.partition(":")
        if not (ms.isascii() and ms.isdigit()) or not 1 <= int(ms) <= ETAPE_MAX_MS:
            raise Refused(f"duree de 1 a {ETAPE_MAX_MS} ms attendue : {mot}")
        boutons, axes = 0, dict.fromkeys(AXES, 0)
        for nom in noms.lower().split("+"):
            axe, egal, valeur = nom.partition("=")
            if egal and axe in AXES:
                bas, haut = (0, 255) if axe in ("lt", "rt") else (-32768, 32767)
                try: axes[axe] = int(valeur)
                except ValueError: raise Refused(f"nombre attendu : {nom}")
                if not bas <= axes[axe] <= haut:
                    raise Refused(f"{nom} : de {bas} a {haut}")
            elif not egal and nom in BOUTONS:
                boutons |= BOUTONS[nom]
            else:
                raise Refused(f"touche inconnue : {nom}")
        out.append(struct.pack(">IHBB4h", int(ms), boutons, *(axes[a] for a in AXES)))
        total += int(ms)
    if not 1 <= len(out) <= ETAPES or total > SUITE_MAX_MS:
        raise Refused(f"de 1 a {ETAPES} etapes, {SUITE_MAX_MS // 1000} s en tout")
    return out


def duree_ms(etapes):
    return sum(struct.unpack_from(">I", e)[0] for e in etapes)
