# Importance des joueurs et impact des indisponibilités

## Objectif
Enrichir la page Composition d'équipe et préparer une intégration contrôlée des absences dans les prédictions. Les données disponibles, leur fraîcheur et leur fiabilité restent visibles. Aucune absence n'est déduite d'un champ vide ou d'une composition non communiquée.

## État actuel audité
- PitchAPI fournit des snapshots de compositions et des observations LATEST, mais cela ne constitue pas encore une base complète de statistiques individuelles sur la saison.
- Les disponibilités ChatGPT sont sourcées, historisées, importées de manière idempotente et consolidées dans chatgpt-latest.json.
- Le schéma availability contient joueur, côté, catégorie, statut, confiance, source URL, date de vérification et détails.
- L'interface composition affiche les compositions PitchAPI; player-availability.html est un workflow de recherche/import.
- Aucune source statistique joueur complète n'a été confirmée à ce stade. Le score d'importance ne doit donc pas être activé sans audit de couverture.

## Étapes de développement

### Phase 0 — Audit des sources (obligatoire)
1. Vérifier les sources actuellement accessibles pour minutes, titularisations, apparitions, contributions offensives/défensives, position et identifiant joueur.
2. Mesurer la couverture par ligue, équipe, joueur et saison.
3. Déterminer si les identifiants permettent un rapprochement fiable avec les noms des faits availability et les lineups PitchAPI.
4. Si couverture insuffisante, score = non évalué; ne pas fabriquer de valeurs.

### Phase 1 — Importance individuelle (module indépendant)
Score de 0 à 100, avec pondérations initiales à tester:
- Titularisations récentes: 35%
- Minutes jouées: 25%
- Régularité de participation: 20%
- Contribution statistique disponible: 15%
- Rôle/poste: 5%

Les pondérations sont des paramètres expérimentaux, non des valeurs validées. Les calculs utilisent des données normalisées et une fenêtre saison en cours, avec une fenêtre récente complémentaire si elle est disponible. La contribution statistique est adaptée au poste et aux champs réellement présents. Les poids sont renormalisés uniquement parmi les critères disponibles, et la couverture est signalée.

Classification initiale (à valider):
- 80–100: joueur clé
- 65–79: titulaire majeur
- 45–64: joueur régulier / rotation
- 0–44: rôle limité

Chaque résultat contient score, classe, données utilisées, nombre de matchs/minutes, coverage et confidence. Données insuffisantes => importance non évaluée.

### Phase 2 — Évaluation d'une absence
Chaque fait availability conserve son statut et sa confiance. Coefficients initiaux expérimentaux:
- Confirmé: 1.00
- Probable: 0.75
- Incertain: 0.40
- Faible/non vérifié: 0.00

Impact individuel = importance normalisée × coefficient de certitude × facteur de poste/rôle. Le résultat ne sera pas présenté comme une probabilité.

### Phase 3 — Impact équipe et secteur
Agrégation séparée par gardien, défense, milieu et attaque. Détecter les absences concentrées dans un même secteur et tenir compte, si données disponibles, de la profondeur/remplaçants. Éviter la simple somme qui surestime les absences multiples; appliquer une saturation et documenter la méthode.

Afficher un indice global par équipe, le détail par secteur, le nombre d'absents confirmés/incertains et un niveau de confiance. Si le poste ou l'importance manque, signaler « impact non évalué ».

### Phase 4 — Interface
Dans Composition d'équipe, garder les tabs Compositions et Disponibilités et ajouter un résumé d'impact:
- Joueur, équipe, poste
- Statut (confirmé/probable/incertain)
- Importance (clé/titulaire majeur/rotation/rôle limité/non évalué)
- Score et fiabilité
- Secteur
- Impact de l'absence
- source et date
- synthèse par équipe et secteur

Ne jamais remplacer « aucune information » par « disponible ».

### Phase 5 — Intégration prédictive, après validation
Au départ, produire un facteur/rapport expérimental non appliqué au modèle. Backtest sur matchs passés avec informations availability disponibles avant le kickoff. Comparer baseline et modèle avec absences:
- calibration des probabilités
- log loss / Brier
- performance par marché
- échantillon et couverture
- ablation par poste et niveau d'impact

N'activer un ajustement dans le moteur que si le backtest montre une amélioration robuste. Le signal doit être neutralisé si disponibilité, importance ou fraîcheur sont insuffisantes.

## Principes de sécurité des données
- Source et date requises pour chaque absence.
- Distinguer confirmed/probable/uncertain.
- Une recherche vide ne supprime pas un fait historique sourcé.
- Les données PitchAPI et availability restent des sources distinctes.
- Aucune note de joueur ou impact n'est inventé.
- Scores d'importance et d'impact ne sont pas des probabilités.
- Pas de malus prédictif automatique avant validation/backtest.

## Tests attendus
- Pondérations renormalisées avec champs manquants.
- Joueur avec peu d'apparitions => confiance faible/non évalué selon couverture.
- Titularisations/minutes cohérentes donnent un score plus élevé qu'un joueur de rotation.
- Statut confirmé > probable > incertain > faible.
- Absence d'une source ou date => données invalides ou non évaluées.
- Deux absences d'un secteur sont agrégées avec saturation.
- Données availability vides n'affectent pas le modèle.
- Backtest reproductible, aucun leakage post-kickoff.
