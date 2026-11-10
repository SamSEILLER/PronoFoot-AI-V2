# Plan global — onglet Analyse

> Document de pilotage du parcours Analyse en 6 étapes. État au 10 novembre 2026. Les éléments cochés correspondent uniquement aux travaux vérifiés dans le dépôt ; une fonctionnalité planifiée n'est pas considérée comme implémentée.

## Objectif

Construire une analyse progressive d'un match qui estime le nombre total de buts, explicite les incertitudes et aide à décider si un marché présente une opportunité réellement vérifiable. Le parcours doit afficher une étape après l'autre et conserver la maquette existante.

## Décisions de cadrage validées

- Période statistique : toute la saison en cours (dernière saison disponible pour chaque compétition).
- Périmètre de comparaison : même compétition uniquement.
- Interface : affichage progressif, une étape après l'autre.
- Maquette : conserver l'existant ; ne pas engager de refonte visuelle dans le cadre de ces étapes.
- Priorité : qualité et traçabilité des données ; NO BET si les éléments sont insuffisants.

## Parcours en 6 étapes

### Étape 1 — Statistiques de buts par compétition et saison

Constituer la base descriptive utilisée par les étapes suivantes.

- [x] Générateur des statistiques saisonnières présent (src/pronofoot/season_stats.py).
- [x] Filtrage des matchs terminés, scores valides et identités d'équipes.
- [x] Agrégation par compétition, saison et équipe.
- [x] JSON data/processed/season-goals.json généré et versionné.
- [x] Contrôles de cohérence interne du snapshot effectués.
- [x] Recalcul indépendant sur 12/12 compétitions : 1 780 matchs, 272 équipes, aucun écart avec le JSON.
- [x] Étendre ce recalcul à Premier League, La Liga, MLS et J1 League : 1 068 matchs, 90 équipes, aucun écart.
- [x] Rapport qualité : 0 identifiant de match manquant sur le snapshot ; confirmation indépendante sur les douze sources.
- [ ] Contrôler les formats de saison atypiques au-delà des deux formats observés (`2026/2027` et `2026`).
- [x] Workflow GitHub Actions Tests Python créé pour exécuter pytest sur les changements de `main` et les pull requests.

Détail et audit : [Analyse — statistiques de buts par compétition et saison](analysis-season-goals.md).  
Contrôle CI : [Workflow GitHub Actions — Tests Python](workflow-tests-python.md).  
Contrôle automatisé : [Workflow GitHub Actions — Tests Python](workflow-tests-python.md).

### Étape 2 — Raccordement des données à l'interface

Rendre les statistiques disponibles dans l'onglet Analyse sans modifier la maquette validée.

- [x] Génération et copie du JSON prévues dans le workflow PitchAPI.
- [x] Vérifier le JSON publié : blob SHA identique au fichier moteur.
- [x] Identifier le point d'entrée : `scripts/display/matches.js` chargé par `index.html`.
- [x] Confirmer le chargement production, l'indexation et le rendu des cinq marchés dans `Analyse & IA`.
- [x] Confirmer le rapprochement par compétition, saison et identifiants stables ; les 136 matchs de démonstration ont des équipes présentes dans le JSON.
- [x] Confirmer les états d'indisponibilité et l'interception des erreurs de chargement dans le code.
- [ ] Tester le rendu en production sur un vrai match futur : la liste publiée est actuellement vide.
- [ ] Vérifier/afficher la fraîcheur du JSON (`generated_at_utc`).
- [x] Mode test : chargement des statistiques saisonnières activé pour consultation, en lecture seule ; aucun résultat passé ni fichier source n'est modifié.
- [ ] Tester ordinateur et mobile en préservant la maquette.

### Étape 3 — Analyse offensive et défensive

Évaluer séparément les forces offensives et défensives de chaque équipe, sur les matchs admissibles de la même compétition et de la saison retenue.

- [ ] Définir les indicateurs offensifs (buts marqués, régularité, fréquence de matchs avec but, etc.).
- [ ] Définir les indicateurs défensifs (buts encaissés, fréquence de clean sheets, etc.).
- [ ] Préciser les dénominateurs, la taille d'échantillon et le traitement domicile/extérieur.
- [ ] Signaler les données insuffisantes et éviter les comparaisons trompeuses.
- [ ] Vérifier l'absence de fuite temporelle : aucune rencontre postérieure au match analysé.
- [ ] Présenter les forces, faiblesses et limites de chaque équipe.

### Étape 4 — Confrontation des deux équipes

Croiser les profils des deux adversaires pour caractériser le match, sans confondre constat statistique et prédiction.

- [ ] Comparer l'attaque de l'équipe A à la défense de l'équipe B.
- [ ] Comparer l'attaque de l'équipe B à la défense de l'équipe A.
- [ ] Tenir compte du terrain (domicile/extérieur) si la couverture le permet.
- [ ] Mettre en évidence convergences, contradictions et facteurs d'incertitude.
- [ ] Produire une synthèse lisible des scénarios de match plausibles.

### Étape 5 — Prédiction du nombre de buts

Estimer le total de buts du match et les probabilités associées aux seuils de marchés.

- [ ] Définir les variables d'entrée et les règles de qualité minimales.
- [ ] Choisir et documenter une méthode de référence (Poisson, puis Dixon-Coles si les données et validations le justifient).
- [ ] Estimer les buts attendus pour chaque équipe et le total attendu.
- [ ] Calculer les probabilités Over/Under pertinentes, avec intervalle d'incertitude ou estimation prudente lorsque possible.
- [ ] Valider calibration et performance sur un historique hors échantillon.
- [ ] Comparer les résultats à des baselines simples et effectuer des stress tests.
- [ ] Refuser toute probabilité si les données ne permettent pas une estimation défendable.

### Étape 6 — Décision de pari et analyse des échecs

Transformer la prédiction en décision prudente, puis apprendre des paris effectivement clôturés.

**Avant le match — décision**
- [ ] Identifier les marchés et cotes réellement disponibles ; ne jamais inventer de cote.
- [ ] Calculer cotes justes, espérance et value uniquement avec des cotes vérifiées.
- [ ] Comparer les marchés, contrôler les contradictions et les scénarios défavorables.
- [ ] Attribuer un score de robustesse SR distinct de la probabilité.
- [ ] Conclure par PARIER, BOF, À ÉVITER ou NO BET ; préciser les facteurs d'invalidation et le risque.

**Après le match — analyse des échecs**
- [ ] Enregistrer la prédiction initiale, les probabilités, la cote, le marché et le résultat réel.
- [ ] Comparer les buts attendus et les buts observés, ainsi que l'issue du marché.
- [ ] Diagnostiquer les causes possibles : données manquantes/erronées, composition ou événement imprévu, hypothèses tactiques, variance, modèle mal calibré ou cote inadéquate.
- [ ] Distinguer une erreur de prédiction d'un résultat défavorable dû à la variance ; un pari perdant ne prouve pas à lui seul que le modèle est mauvais.
- [ ] Suivre les performances sur un échantillon suffisant (calibration, score probabiliste, rendement et closing line si disponible).
- [ ] Documenter les corrections à apporter sans surajuster le modèle à un match isolé.

## Règles transversales de fiabilité

- Distinguer données confirmées, probables, incertaines et indisponibles.
- Afficher la date de génération, la compétition, la saison et le nombre de matchs utilisés.
- Toujours préciser si une valeur est issue des fichiers, d'une vérification externe ou d'une estimation du modèle.
- Ne pas qualifier un pari de « value » sans cote réelle et vérifiable.
- Aucun pari n'est sûr ou garanti. La décision NO BET est pleinement valide.
- Bankroll de référence : 2 000 € ; plafond par pari : 100 € ; exposition maximale par étude : 300 €.

## État global

- Étape 1 : **audit des agrégats terminé** — génération, cohérence interne et recalcul indépendant sur 12/12 compétitions (1 780 matchs, 272 équipes, aucun écart). Les formats atypiques de saison et l'exhaustivité externe des historiques restent à surveiller.
- Étape 2 : **raccordement technique confirmé, validation runtime incomplète** — JSON publié identique et rendu présent dans `matches.js`, mais aucun match futur réel n'est actuellement publié pour un test de bout en bout.
- Étapes 3 à 6 : **planifiées, non implémentées ou non vérifiées** dans le cadre des travaux documentés ici.

Ce plan organise les six étapes de l'onglet Analyse. Il ne prétend pas certifier l'état de fonctionnalités qui n'ont pas encore été auditées dans le code.
