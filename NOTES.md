# Notes techniques

Constaté sur une seule console, noyau 17559. « Supposé » veut dire pas prouvé.

## Dialogue avec le PC

- Une zone en mémoire (`greffon/xpilot.h`, `pc/zone.py`), lue et écrite par XBDM. `setmem` écrit octet par octet : les données
  d'abord, relues, puis un seul octet qui valide.
- Rien n'est inscrit ni détourné au démarrage. Le greffon attend 15 s, puis n'agit que sur un ordre, et se retire après.
- Après des démarrages ratés, il démarre en mode minimal.

## Images par seconde

- `VdSwap` prévient lui-même le système, par l'événement 8 de `VdCallGraphicsNotificationRoutines`. Le greffon s'inscrit avec
  `VdRegisterGraphicsNotification` : aucune instruction du noyau n'est changée.
- Notre fonction est appelée sur le fil du jeu, pendant qu'un verrou du noyau est pris.
- Vérifié avec le compteur d'un portage xSDK : même nombre d'images.

## Manette

- Un seul mot de `XamInputGetState` (xam 401) est remplacé par un saut, le temps d'un ordre, puis remis. Le relais est dans une
  place vide de XAM, relue avant d'écrire.
- Les appuis s'ajoutent à ceux de la vraie manette. Rien si `XamIsUIActive`.

## Copie de l'image

- L'adresse vient des registres de l'affichage (`D1GRPH`), le jeu arrêté dans la notification de `VdSwap`.
- La mémoire physique se voit à trois endroits : 0xA0000000 (portage xSDK, écriture combinée, lente à relire), 0xC0000000 (Dead
  or Alive 4 et Omni360, avec cache) et 0xE0000000. Le cache est vidé avant de lire.
- Arrêter le jeu n'arrête pas la puce graphique : elle peut reprendre l'image affichée pour dessiner la suivante. Le greffon
  attend 50 ms, copie, compare avec la mémoire et recommence si elle a changé, trois fois au plus.
- 4 Mo au plus à la fois, pris dans la réserve du système, avec 2 Mo toujours laissés libres. Une image 1920x1080 se fait donc en
  deux morceaux, pris à deux moments.
- `screenshot` de XBDM annonce 640x480 pour un portage xSDK et n'envoie que le haut de l'image.

## Blocages de la console, cause inconnue

| | Programme | Au moment du blocage |
|---|---|---|
| 1 | Dead or Alive 4, version 4 | `screenshot` de XBDM, juste après un appui |
| 2 | Omni360, version 4 | copie par le greffon, juste après un appui |
| 3 | Omni360, version 6 | copie finie et greffon retiré ; le PC devait lire l'image |
| 4 | Omni360, version 7 | copie finie, pendant le retrait ; aucun appui |

Depuis la version 6, chaque étape est écrite et forcée sur le disque avant d'être faite. Les blocages 3 et 4 arrivent peu après une
copie dans Omni360, à deux endroits différents du code : supposé, une suite de la copie, pas une étape précise.
