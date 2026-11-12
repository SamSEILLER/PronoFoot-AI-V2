# Onglet Analyse — feuille de route

> État vérifié le 12 novembre 2026 dans les dépôts moteur et interface. Une étape n'est dite validée que pour les contrôles explicitement réalisés ; un contrôle de code ne vaut pas test navigateur.

## Cadrage validé

- Période : toute la dernière saison disponible pour chaque compétition.
- Comparaison : même compétition et même saison uniquement.
- Interface : progression étape par étape.
- Conserver la maquette actuelle.
- Distinguer statistiques historiques et probabilités prédictives. NO BET si les données ou les cotes sont insuffisantes.

## Avancement

| Étape | État | Validation et reste à faire |
|---|---|---|
| 1. Base statistique | **Validée sur le snapshot audité** | Générateur et tests présents ; 12 compétitions, 1 780 matchs et 272 équipes recalculés indépendamment le 10/11 sans écart. Formats de saison atypiques et exhaustivité externe restent à surveiller. |
| 2. Raccordement interface | **Raccordé ; test visuel restant** | JSON publié, chargé par `matches.js`, indexé par compétition/saison et identifiants équipe. Au 12/11 : 109 matchs futurs (20–25/11), 109/109 avec les deux équipes présentes dans les statistiques. Le test navigateur desktop/mobile et la vérification du rendu réel restent à faire. |
| 3. Profils offensifs/défensifs | **Données disponibles ; analyse à compléter** | Le JSON contient buts marqués/encaissés, moyennes et splits domicile/extérieur ; l'interface affiche déjà des moyennes et fréquences descriptives. Il reste à formaliser les indicateurs, seuils d'échantillon et comparaisons contextualisées. |
| 4. Confrontation des équipes | **À faire** | Comparer attaque/défense des adversaires, domicile/extérieur et limites d'échantillon, sans transformer les constats en probabilités. |
| 5. Prédiction des buts | **Partiellement présente, non validée** | Le moteur exporte des λ pré-match par équipe avec un modèle Poisson baseline. Calibration, validation hors échantillon, intervalles d'incertitude et stress tests ne sont pas établis. Ne pas présenter ces λ comme un modèle calibré. |
| 6. Décision et retour après match | **À faire** | Relier marchés et cotes réels, calculer value seulement si les prix sont disponibles, définir SR et journaliser les résultats pour évaluer le modèle. |

## Contrôles de données actuels

Snapshot interface vérifié le 12/11/2026 :
- `season-goals.json` : généré le 12/11 à 04:56 UTC ; 12 compétitions et 272 équipes.
- `matches_future.json` : 109 matchs du 20 au 25 novembre 2026 ; les identifiants des deux équipes sont présents dans les statistiques de leur compétition.
- `site-status.json` : historique PitchAPI COMPLETE, 12/12 compétitions, statut global OK.
- `odds_latest.json` : NO_FIXTURES, zéro événement et zéro cote au dernier relevé (08:39 UTC le 12/11). Le statut technique frais ne signifie donc pas que des prix sont disponibles.

Le contrôle indépendant de l'étape 1 du 10/11 confirme la cohérence des agrégats avec les fichiers historiques du dépôt. Il ne certifie pas chaque résultat auprès de PitchAPI ni l'exhaustivité de la saison.

## Critères avant d'avancer vers les paris

- Afficher la source, la date de génération, la compétition, la saison et l'échantillon.
- Aucune donnée postérieure au coup d'envoi du match analysé.
- Séparer faits confirmés, données incertaines et estimations du modèle.
- Probabilités et cotes justes uniquement après validation du modèle ; value uniquement avec une cote réelle et horodatée.
- SR distinct de la probabilité ; expliciter les scénarios d'invalidation.
- NO BET si couverture, calibration ou prix sont insuffisants.

## Prochaine étape utile

Terminer le contrôle visuel de l'étape 2 sur un vrai match futur, desktop et mobile. Ensuite seulement, formaliser les indicateurs de l'étape 3 et leurs dénominateurs.

## Références

- Détail de l'audit statistique : [analysis-season-goals.md](analysis-season-goals.md)
- Tests Python : [workflow-tests-python.md](workflow-tests-python.md)
- Workflows de collecte/publication : [workflows.md](workflows.md)
