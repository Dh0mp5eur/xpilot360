# xpilot360

> **Expérimental.** La console s'est figée plusieurs fois pendant les essais, et la cause n'est pas connue. À n'utiliser que
> sur sa propre console, avec un moyen de secours prêt. Aucune garantie.

**English:** an experimental tool that lets a PC test Xbox 360 games on real hardware without modifying them: a DashLaunch
plugin plus a Python program that launches a game, plays controller input, takes screenshots and measures the frame rate.
Kernel 17559 only. The console froze several times during testing, for reasons still unknown. Documentation is in French.

## Ce que ça fait

Un greffon DashLaunch (`xpilot360.xex`) et un programme Python sur PC, reliés par XBDM (port 730). Le jeu n'est pas modifié.

| Commande | Effet |
|---|---|
| `lancer` | démarre un jeu, ou revient au tableau de bord |
| `appuyer` | ajoute des appuis à ceux de la vraie manette, en joueur 1 |
| `capture` | copie l'image affichée |
| `mesurer` | compte les images par seconde |
| `suite` | enchaîne appuis et images, et s'arrête à la première anomalie |
| `etat` | dit si le greffon est vivant |

`pc/xpilot.py --help` explique toutes les commandes.

## État

Essayé sur **une seule console** (Jasper, noyau 17559, exploit ABadAvatar, Omni360), avec deux jeux : Driver 2 (portage fait
avec xSDK) et Dead or Alive 4.

- Avec la version 7 : 23 images sur 23 dans ces deux jeux, sans blocage. Le jeu s'arrête 67 à 156 ms par image.
- **Quatre blocages complets de la console** avec les versions 4 à 7, dont trois autour d'une image prise sur Omni360. L'outil
  refuse donc les images sur un tableau de bord. Le premier est arrivé dans un jeu, avec `screenshot` de XBDM
  (`capture --par console`) : à éviter.

## Limites

- Noyau **17559** seulement. Le greffon compare le système à ce qu'il attend et refuse d'agir s'il diffère.
- Une vraie manette doit être allumée en joueur 1.
- Rien n'est ajouté quand le Guide ou une fenêtre du système est ouverte, par exemple « Se connecter ».
- Le greffon peut s'endormir quand le tableau de bord assombrit l'écran ; relancer un programme le réveille.
- Pas de jeux de la première Xbox.

## Il faut

- Une console qui exécute du code non signé, avec DashLaunch et le greffon Xbdm, et la place `plugin5` libre dans
  `launch.ini`. L'installation s'arrête si ce n'est pas le cas.
- **Un secours testé avant** : par exemple une clé USB qui démarre avec son propre `launch.ini`, sans ce greffon.
- Sur le PC : Linux, Python 3, le compilateur de [xSDK](https://github.com/xenosworks/xsdk). Pour les tests : `qemu-ppc` et
  `powerpc-linux-gnu-gcc`.

## Construire

Le greffon contrôle quelques instructions du système de Microsoft avant d'agir. **Elles ne sont pas fournies ici** : chacun les
tire de sa propre console, une seule fois, par simple lecture.

```sh
export XBOX_HOST=<adresse de la console>
pc/xpilot.py noyau            # depuis le tableau de bord ; copie dans sauvegardes/<date>/
pc/xpilot.py systeme          # copie dans sauvegardes/<autre date>/, environ 7 Mo
outils/entete_noyau.py sauvegardes/<date> sauvegardes/<autre date>
echo 'TOOLCHAIN := <chemin>/bin/powerpc-xsdk-elf-' > local.mk
make                          # build/xpilot360.xex
make test                     # tout se passe sur le PC
```

`sauvegardes/`, `essais/`, `local.mk` et `greffon/noyau17559.h` sont hors de Git. **Ne pas les publier.**

## Installer

```sh
pc/xpilot.py releve           # lit et sauvegarde launch.ini, vérifie que la place est libre
pc/xpilot.py installer        # envoie le greffon et remplit plugin5
# redémarrer la console, attendre 90 s
pc/xpilot.py etat
pc/xpilot.py verifier
pc/xpilot.py retirer          # pour revenir au launch.ini d'avant
```

## Exemple

```sh
pc/xpilot.py lancer '\Device\Harddisk0\Partition1\Jeux\MonJeu\default.xex'
pc/xpilot.py suite "appui start:120 ; attendre 3 ; image ; appui rt=255:2000 ; image" --programme default.xex
```

Les images et le journal sont dans `essais/<date>/`. Si la console ne répond plus, ne pas insister : regarder l'écran, redémarrer,
puis lire `etat --journal`. Le greffon y note chaque étape d'une copie avant de la faire.

## Sources et remerciements

- [xSDK](https://github.com/xenosworks/xsdk) (MIT) : le dossier `xsdk/` en est une copie partielle, voir `xsdk/LICENSE`.
- Idées seulement, aucun code repris : [AnyLink360](https://github.com/Tupapa2712/AnyLink360),
  [Omni360](https://github.com/JustGillin/omni360), [Blue360](https://github.com/sebastian09781/Blue360),
  [WirelessInput360](https://github.com/UncreativeXenon/WirelessInput360).

## Licence

MIT, voir `LICENSE`. Le dossier `xsdk/` garde la sienne, MIT aussi.

Projet indépendant, sans lien avec Microsoft ni avec les éditeurs des jeux cités. Écrit avec l'aide de Claude (Anthropic).
