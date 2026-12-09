# Règles de sélection NON — référence commune

Version applicable à compter du 9 décembre 2026.

## Moteurs V1 et V1.1 — fréquences historiques

Pour chacun des marchés O1.5, O2.5 et BTTS :

- **NON sans exception** si la fréquence historique de l'équipe à domicile dans son contexte domicile **et** celle de l'équipe visiteuse dans son contexte extérieur sont toutes deux **inférieures ou égales à 30 %**.
- **Sinon NEUTRE si le OUI n'est pas validé.**
- L'historique insuffisant reste indisponible ; il ne produit pas un NON.

Cette règle remplace les anciens seuils NON de 20 %, 27 % et 35 %. Les seuils OUI et les exceptions OUI propres à chaque moteur restent inchangés.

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
