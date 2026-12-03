# Feuille de route — amélioration des prédictions

## Objectif

Améliorer la qualité prédictive de PronoFoot-AI en mesurant les performances hors échantillon avant toute modification des moteurs. La priorité est la robustesse et la calibration, pas l'ajout systématique de critères.

## Phases prévues

### Phase 1 — Laboratoire de backtest (en cours)

Construire un laboratoire indépendant des moteurs qui évalue V1, V1.1, V2 et V3 sur leurs snapshots historiques réellement disponibles.

Livrables :
- audit de couverture, fraîcheur, intégrité et comparabilité des archives ;
- jeu d'évaluation commun par match, marché et moteur, sans recalcul rétroactif des prédictions ;
- métriques adaptées à la nature de chaque moteur ;
- backtest chronologique et analyses par compétition / période / seuil ;
- rapport reproductible, avec tailles d'échantillon et limites explicites.

Spécification et audit initial : [Laboratoire de backtest](backtest-lab.md).

### Phase 2 — Nouveau modèle de buts (V4 expérimental)

- améliorer l'estimation des buts attendus domicile / extérieur (λ) ;
- étudier la pondération temporelle, la force des adversaires et la séparation domicile/extérieur ;
- comparer Poisson indépendant et Dixon-Coles ;
- conserver V1, V1.1, V2 et V3 comme références, sans remplacement automatique.

### Phase 3 — Calibration des probabilités

- mesurer la calibration par marché et par plage de probabilité ;
- tester des méthodes de calibration uniquement sur un jeu d'entraînement distinct ;
- valider sur une période ultérieure jamais utilisée pour le réglage ;
- publier les probabilités centrales et leur incertitude, avec un statut « non calibré » tant que la preuve est insuffisante.

### Phase 4 — Ensemble et comparaison aux cotes

- combiner uniquement les modèles qui apportent une amélioration démontrée hors échantillon ;
- apprendre les pondérations sans fuite temporelle ;
- intégrer les cotes réelles et leur marge lorsque les données sont disponibles ;
- calculer cote juste, espérance et value seulement avec une cote vérifiée ;
- produire un verdict PARIER / BOF / NO BET fondé sur la robustesse et le prix.

## Règles de gouvernance

- Aucun moteur existant n'est modifié pendant la Phase 1.
- Les snapshots pré-match sont la source de vérité : aucune prédiction historique ne doit être recalculée avec des données postérieures au coup d'envoi.
- Les données confirmées, probables, incertaines et indisponibles restent distinguées.
- Toute métrique est accompagnée de son nombre de matchs évalués.
- Les petits échantillons sont signalés et ne justifient pas de conclusion ferme.
- Les paramètres sont réglés sur le passé et évalués sur une période chronologiquement postérieure.
- Une amélioration n'est retenue que si elle est reproductible et supérieure à la référence sur des données non utilisées pour son réglage.
