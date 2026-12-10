# Règles de décision NON — moteurs V2 et variantes V2.x

Version applicable à compter du 10 décembre 2026.

## Moteurs V1 — fréquences historiques

Pour O1.5, O2.5 et BTTS :
- OUI uniquement si les deux fréquences historiques atteignent chacune 80 %.
- Aucune exception OUI.
- Aucun verdict NON : si le OUI n'est pas validé, le verdict est NEUTRE.
- Un historique insuffisant reste indisponible.

## Moteurs V2 et toutes les variantes V2.x — probabilités

Pour chacun des marchés O1.5, O2.5 et BTTS :

1. Le OUI conserve le seuil propre au moteur et au marché.
2. Si le OUI n'est pas validé, calculer la probabilité NON par 100 % moins la probabilité OUI.
3. **NON uniquement si la probabilité NON est strictement supérieure à 70 %.**
4. Sinon **NEUTRE**.

La borne est stricte : 70,00 % donne NEUTRE ; 70,01 % valide le NON. Les fréquences historiques ne servent pas à déclencher le NON des moteurs V2.x.

## Priorité et données manquantes

- Le OUI a priorité lorsqu'il satisfait son seuil.
- Le NON n'est jamais attribué si la donnée requise pour le calcul de sa condition est absente ou invalide.
- Ces règles ne garantissent pas un résultat sportif et ne constituent pas une calibration des probabilités.
