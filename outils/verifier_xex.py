#!/usr/bin/env python3
"""Controle d'un greffon .xex avant tout envoi, sans utiliser le code qui l'a fabrique (elf2xex.py).

Adresse, taille, type de module, fonctions importees (liste fermee), sommes SHA-1, et contenu identique a l'ELF.
"""
import argparse, hashlib, struct, sys

# Tout ce que le greffon a le droit d'importer. Un ajout se decide, il ne se decouvre pas.
PERMIS = {("xboxkrnl.exe", n) for n in (
    0x003,  # DbgPrint
    0x00D,  # ExCreateThread
    0x05A,  # KeDelayExecutionThread
    0x0BA,  # MmAllocatePhysicalMemoryEx
    0x0BD,  # MmFreePhysicalMemory
    0x0BE,  # MmGetPhysicalAddress
    0x0BF,  # MmIsAddressValid
    0x0C4,  # MmQueryAddressProtect
    0x0C6,  # MmQueryStatistics
    0x0CF,  # NtClose
    0x0D2,  # NtCreateFile
    0x0DB,  # NtFlushBuffersFile
    0x0E8,  # NtQueryInformationFile
    0x0F0,  # NtReadFile
    0x0FF,  # NtWriteFile
    0x125,  # RtlEnterCriticalSection
    0x12E,  # RtlInitializeCriticalSection
    0x130,  # RtlLeaveCriticalSection
    0x14D,  # _vsnprintf
    0x158,  # XboxKrnlVersion
    0x193,  # XexExecutableModuleHandle
    0x195,  # XexGetModuleHandle
    0x197,  # XexGetProcedureAddress
    0x1AF,  # ExLoadedImageName
    0x1A2,  # XexUnloadImageAndExitThread
)}
PERMIS |= {("xam.xex", 0x2EC)}      # XamIsUIActive
PAGE = 0x1000
CODE, DONNEES, LECTURE = 1, 2, 3


class Mauvais(Exception):
    pass


def exiger(vrai, texte):
    if not vrai:
        raise Mauvais(texte)


def sha1(*parts):
    return hashlib.sha1(b"".join(parts)).digest()


def lire_elf(d):
    """entree, sections chargees (adresse, taille, octets), symboles"""
    exiger(d[:6] == b"\x7fELF\x01\x02", "ELF : pas du PowerPC 32 bits")
    entree, debut, n = struct.unpack(">I", d[24:28])[0], struct.unpack(">I", d[32:36])[0], struct.unpack(">H", d[48:50])[0]
    s = [struct.unpack(">10I", d[debut + 40 * i:debut + 40 * i + 40]) for i in range(n)]
    chargees = [(t[3], t[5], b"" if t[1] == 8 else d[t[4]:t[4] + t[5]], t[2]) for t in s if t[2] & 2 and t[5]]
    symboles = {}
    for t in s:
        if t[1] == 2:
            texte = s[t[6]][4]
            for i in range(t[4], t[4] + t[5], 16):
                nom, valeur = struct.unpack(">II", d[i:i + 8])
                symboles[d[texte + nom:d.index(b"\0", texte + nom)].decode()] = valeur
    return entree, chargees, symboles


def verifier(xex, elf, base, fin, permis=PERMIS):
    u32 = lambda o: struct.unpack_from(">I", xex, o)[0]
    exiger(xex[:4] == b"XEX2", "pas un XEX2")
    module, tete, _, securite, nombre = struct.unpack_from(">5I", xex, 4)
    exiger(module == 0x0A, f"type de module 0x{module:X} : pas une DLL systeme")
    options = dict(struct.unpack_from(">II", xex, 0x18 + 8 * i) for i in range(nombre))
    exiger(options.get(0x10201) == base, "adresse de base inattendue dans l'en-tete")

    # Sommes : en-tete, puis chaque page.
    taille = u32(securite + 4)
    exiger(xex[securite + 0x164:securite + 0x178] == sha1(xex[securite + 0x17C:tete], xex[:securite + 8]), "somme de l'en-tete fausse")
    exiger(u32(securite + 0x178) == 0xFFFFFFFF, "region limitee")     # hors de la somme
    exiger(u32(securite + 0x10C) == 0x10000000, "pas en pages de 4 Ko")
    exiger(u32(securite + 0x110) == base, "adresse de base inattendue dans la partie securite")
    exiger(taille % PAGE == 0 and base + taille <= fin, f"image jusqu'a 0x{base + taille:X}, au-dela de 0x{fin:X}")

    # Image, blocs [donnees, zeros].
    o = options[0x3FF]
    longueur, chiffrage, compression = struct.unpack_from(">IHH", xex, o)
    exiger((chiffrage, compression) == (0, 1), "chiffrage ou compression inattendu")
    image, at = bytearray(), tete
    for i in range(o + 8, o + longueur, 8):
        plein, vide = struct.unpack_from(">II", xex, i)
        image += xex[at:at + plein] + bytes(vide); at += plein
    exiger(at == len(xex) and len(image) <= taille, "taille du fichier incoherente")
    image += bytes(taille - len(image))

    pages, attendue = [], xex[securite + 0x114:securite + 0x128]
    exiger(u32(securite + 0x180) == taille // PAGE, "nombre de pages incoherent")
    for i in range(taille // PAGE):
        d = xex[securite + 0x184 + 24 * i:securite + 0x184 + 24 * i + 24]
        exiger(attendue == sha1(image[i * PAGE:(i + 1) * PAGE], d), f"somme de la page {i} fausse")
        exiger(struct.unpack(">I", d[:4])[0] >> 4 == 1, f"page {i} : taille inattendue")
        pages.append(d[3] & 15); attendue = d[4:]

    # Fonctions importees.
    o = options[0x103FF]
    _, textes, nb = struct.unpack_from(">3I", xex, o)
    noms = [n.decode() for n in xex[o + 12:o + 12 + textes].split(b"\0") if n]
    exiger(len(noms) == nb, "noms des bibliotheques incoherents")
    importees, mots, at, attendue = set(), set(), o + 12 + textes, xex[securite + 0x12C:securite + 0x140]
    for _ in range(nb):
        t = u32(at); exiger(sha1(xex[at + 4:at + t]) == attendue, "somme des fonctions importees fausse")
        attendue = xex[at + 4:at + 24]
        qui, combien = struct.unpack_from(">HH", xex, at + 36)
        for adresse in struct.unpack_from(f">{combien}I", xex, at + 40):
            valeur = struct.unpack_from(">I", image, adresse - base)[0]
            exiger(valeur >> 16 & 0xFF == qui, "fonction importee rattachee a une autre bibliotheque")
            importees.add((noms[qui], valeur & 0xFFFF)); mots.add(adresse)
            if valeur >> 24 == 1: mots.add(adresse + 4)
        at += t
    trop = importees - permis
    exiger(not trop, "fonction importee non prevue : " + ", ".join(f"{b} 0x{n:03X}" for b, n in sorted(trop)))

    # Meme contenu que l'ELF, dont le PC tire l'adresse de la zone ; seuls les mots des importations changent.
    entree, sections, symboles = lire_elf(elf)
    exiger(options.get(0x10100) == entree, "entree differente de celle de l'ELF")
    exiger(pages[(entree - base) // PAGE] == CODE, "entree hors du code")
    for adresse, long, octets, drapeaux in sections:
        voulu = CODE if drapeaux & 4 else DONNEES if drapeaux & 1 else LECTURE
        exiger(base + PAGE <= adresse and adresse + long <= base + taille, "section hors de l'image")
        exiger(all(pages[p] == voulu for p in range((adresse - base) // PAGE, (adresse + long - 1 - base) // PAGE + 1)), "protection de page inattendue")
        a, b = bytearray(image[adresse - base:adresse - base + long]), bytearray(octets.ljust(long, b"\0"))
        for m in mots:
            if adresse <= m < adresse + long: a[m - adresse:m - adresse + 4] = b[m - adresse:m - adresse + 4]
        exiger(a == b, f"contenu different de l'ELF a la section 0x{adresse:08X}")
    zone = symboles.get("xpilot_zone")
    exiger(zone is not None, "zone absente de l'ELF")
    exiger(pages[(zone - base) // PAGE] == DONNEES, "zone hors des donnees modifiables")
    exiger(image[zone - base:zone - base + 8] == b"XPILOT1\0", "signature absente de la zone")
    return dict(base=base, fin=base + taille, zone=zone, importees=sorted(importees), octets=len(xex), sha256=hashlib.sha256(xex).hexdigest())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("xex"); p.add_argument("elf")
    p.add_argument("--base", type=lambda t: int(t, 0), required=True)
    p.add_argument("--fin", type=lambda t: int(t, 0), required=True)
    a = p.parse_args()
    try:
        r = verifier(open(a.xex, "rb").read(), open(a.elf, "rb").read(), a.base, a.fin)
    except (Mauvais, struct.error, IndexError, KeyError, ValueError) as e:
        sys.exit(f"verifier_xex : REFUSE : {e!r}")
    print(f"verifier_xex : 0x{r['base']:08X} a 0x{r['fin']:08X} ({r['fin'] - r['base']} octets en memoire, {r['octets']} dans le fichier)")
    print(f"verifier_xex : zone 0x{r['zone']:08X}, {len(r['importees'])} fonctions importees, toutes prevues :",
          " ".join(f"{b.split('.')[0]}:0x{n:03X}" for b, n in r["importees"]))
    print("verifier_xex : sha256", r["sha256"])


if __name__ == "__main__":
    main()
