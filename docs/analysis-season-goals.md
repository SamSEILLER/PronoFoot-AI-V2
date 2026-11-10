# Analyse — statistiques de buts par compétition et saison

> État au 10 novembre 2026. Cette page documente les contrôles de l'étape 1 et le raccordement de l'étape 2 de l'onglet **Analyse**. Les vérifications sont distinguées entre audit du code, recalcul indépendant partiel et validation de bout en bout.

## Objectif et décisions fonctionnelles

- Objectif final de l'onglet : aider à estimer le nombre de buts d'un match.
- Période retenue : toute la saison en cours, au sens de la dernière saison présente dans les données de chaque compétition.
- Périmètre de l'étape 1 : matchs de la même compétition uniquement.
- Parcours de l'interface : affichage progressif, une étape après l'autre.
- Contrainte : conserver la maquette actuelle. Aucun changement visuel n'est inclus dans cet audit.

## Chaîne de données constatée

1. Les matchs normalisés sont lus depuis `data/processed/matches/{slug}.json`.
2. La configuration des compétitions provient de `config/competitions.json`.
3. `src/pronofoot/season_stats.py` calcule les statistiques par équipe, compétition et dernière saison détectée.
4. Le résultat est écrit dans `data/processed/season-goals.json`.
5. Le workflow de synchronisation PitchAPI lance `python -m pronofoot.season_stats`, ajoute le JSON au commit et le copie aussi vers `public-site/data/season-goals.json` pour publication.

Le fichier de sortie observé est donc un agrégat par équipe, et non une prédiction de match. Il fournit des fréquences historiques qui pourront alimenter les étapes ultérieures de l'analyse.

## Contrat du JSON observé

Fichier : `data/processed/season-goals.json`

Métadonnées observées :
- `schema_version` : 1
- `provider` : `pitchapi_processed_history`
- `generated_at_utc` : `2026-11-10T05:17:31.179213Z`
- `scope` : `same_competition_same_latest_season`
- `markets` : `over_0_5`, `over_1_5`, `over_2_5`, `over_3_5`, `under_2_5`

Chaque compétition contient son identifiant, son nom, son pays, la saison sélectionnée, le nombre de matchs comptabilisés et la liste des équipes. Chaque équipe expose notamment :
- `team_id`, `team_name`, `played`
- `goals_for`, `goals_against`, `average_total_goals`
- les compteurs plats des cinq marchés
- `markets.<market>.count`, `played` et `percentage`

Le bloc `quality` décrit les compétitions configurées et avec données, les matchs scannés/comptabilisés et les motifs d'exclusion.

**Sens des marchés :** les seuils sont calculés sur le total de buts du match de chaque équipe (buts domicile + buts extérieur), puis rapportés au nombre de matchs joués par cette équipe. Ce ne sont pas des fréquences de buts marqués par l'équipe seule.

## Audit ponctuel du JSON publié

Données réellement lues dans les dépôts au 10 novembre 2026 :
- 12 compétitions présentes dans le JSON ; 272 entrées équipe.
- 1 780 matchs comptabilisés sur 9 406 enregistrements scannés.
- 12 compétitions sur 12 configurées ont des données.
- 7 626 enregistrements exclus car hors de la dernière saison sélectionnée.
- Le compteur `matches_missing_id` vaut 0 dans le rapport qualité généré.
- Le JSON moteur et le JSON publié dans le dépôt d'interface ont le même blob SHA Git : `09c3d6ee2b28c086707832fc89231cb9fef6ce50`.
- Les compteurs d'exclusion affichés pour enregistrements invalides, mauvaise compétition, saison absente, matchs non terminés, identité manquante, score invalide et doublons sont tous à zéro.
- Contrôle de cohérence effectué sur les 272 équipes : compteurs plats et compteurs imbriqués identiques, dénominateurs égaux à `played`, pourcentages conformes aux fractions arrondies ; aucune anomalie détectée par ces contrôles.

Couverture du snapshot :
| Compétition | Saison | Matchs | Équipes |
|---|---:|---:|---:|
| Premier League | 2026/2027 | 100 | 20 |
| Bundesliga | 2026/2027 | 81 | 18 |
| La Liga | 2026/2027 | 119 | 20 |
| Serie A | 2026/2027 | 110 | 20 |
| Ligue 1 | 2026/2027 | 90 | 18 |
| Ligue 2 | 2026/2027 | 98 | 18 |
| Belgian Pro League | 2026/2027 | 99 | 18 |
| Primeira Liga | 2026/2027 | 90 | 18 |
| MLS | 2026 | 510 | 30 |
| Ligue des champions UEFA | 2026/2027 | 72 | 36 |
| Ligue Europa UEFA | 2026/2027 | 72 | 36 |
| J1 League | 2026 | 339 | 20 |

Ces contrôles vérifient la cohérence interne du JSON, pas l'exactitude de chaque résultat par rapport à la source PitchAPI. Les saisons et volumes sont ceux du snapshot, pas une garantie de couverture exhaustive de la saison entière.

### Recalcul indépendant des agrégats — contrôle complet du 10 novembre

Le recalcul indépendant a maintenant été étendu aux douze compétitions. Les fichiers sources ont été relus depuis leurs blobs GitHub, y compris les quatre fichiers volumineux qui n'étaient pas renvoyés par l'outil de lecture standard. L'agrégation a été réimplémentée séparément, sans appeler ni importer les fonctions de `season_stats.py`.

Le contrôle compare, pour chaque compétition, la saison sélectionnée, les matchs comptabilisés, les équipes, les buts pour/contre, les compteurs des cinq marchés, les moyennes et les pourcentages imbriqués.

| Compétition | Saison | Matchs recalculés | Équipes |
|---|---:|---:|---:|
| Premier League | 2026/2027 | 100 | 20 |
| Bundesliga | 2026/2027 | 81 | 18 |
| La Liga | 2026/2027 | 119 | 20 |
| Serie A | 2026/2027 | 110 | 20 |
| Ligue 1 | 2026/2027 | 90 | 18 |
| Ligue 2 | 2026/2027 | 98 | 18 |
| Belgian Pro League | 2026/2027 | 99 | 18 |
| Primeira Liga | 2026/2027 | 90 | 18 |
| MLS | 2026 | 510 | 30 |
| Ligue des champions UEFA | 2026/2027 | 72 | 36 |
| Ligue Europa UEFA | 2026/2027 | 72 | 36 |
| J1 League | 2026 | 339 | 20 |
| **Total** | | **1 780** | **272** |

**Résultat du contrôle indépendant :**
- 12 compétitions sur 12 recalculées.
- 1 780 matchs recalculés et comparés au JSON.
- 272 équipes contrôlées.
- 0 écart détecté sur les champs et agrégats comparés.
- 0 identifiant de match manquant dans les sources indépendamment vérifiées.
- Pour les quatre fichiers précédemment inaccessibles : 4 410 enregistrements scannés, 1 068 matchs comptabilisés, 90 équipes et aucun motif d'exclusion autre que les enregistrements hors saison sélectionnée.

Le recalcul confirme donc les agrégats du snapshot sur l'ensemble des douze compétitions. Il valide la cohérence entre les fichiers de matchs présents dans le dépôt et le JSON généré ; il ne constitue pas une vérification externe de chaque résultat auprès de PitchAPI ni une garantie d'exhaustivité de la saison.

Les libellés de saison présents dans le JSON sont de deux formes : `2026/2027` pour dix compétitions et `2026` pour MLS et J1 League. Cela confirme les formats actuellement observés, mais ne valide pas encore tous les formats atypiques possibles.

## Raccordement à l'interface : constat vérifié le 10 novembre

Le dépôt d'interface est séparé : `SamSEILLER/PronoFoot-AI-interface`.

Le premier audit concluait que le raccordement n'était pas démontré, car il s'était limité à examiner `index.html`. Cette conclusion était incomplète : le code fonctionnel est dans `scripts/display/matches.js`.

Constats vérifiés dans le dépôt :

- `data/season-goals.json` existe dans le dépôt d'interface et son blob SHA est identique à celui de `data/processed/season-goals.json` dans le moteur.
- `index.html` charge `scripts/display/matches.js`.
- `matches.js` définit `SEASON_GOALS_URL = "./data/season-goals.json"`.
- En mode production, le fichier est chargé avec `fetch`, un paramètre anti-cache et `cache: "no-store"`.
- Une erreur HTTP ou JSON est interceptée ; le code journalise l'indisponibilité et poursuit avec un index vide.
- `buildSeasonGoalsIndex` indexe les compétitions par identifiant et les équipes par `team_id`.
- `renderSeasonGoalAnalysis` est appelé dans l'onglet de détail `analysis` ("Analyse & IA"). Il exige la même compétition et la même saison que le match sélectionné, puis recherche les deux équipes par identifiant stable.
- Le rendu expose les cinq fréquences Over/Under, le nombre de matchs utilisés et une note précisant que les fréquences historiques ne sont pas des probabilités prédictives.
- Si la compétition, la saison ou une équipe manque, un état indisponible/données insuffisantes est affiché ; aucune autre compétition ou saison n'est utilisée en remplacement.

### Limites constatées

- Le fichier publié `data/matches_future.json` contient actuellement une liste vide (`[]`). Les fichiers du dossier moteur `data/processed/matches_future/` sont également vides à la date de cette vérification. Il n'y a donc pas de rencontre réelle à sélectionner pour un test de bout en bout en mode production.
- Le jeu de démonstration `data/matches_test.json` contient 136 matchs. Les 136 paires de clubs ont été rapprochées avec succès des identifiants équipe de la saison correspondante dans `season-goals.json`. Le 10 novembre 2026, le dépôt d'interface a été modifié pour charger également `season-goals.json` en `TEST_MODE`, afin de permettre la consultation des statistiques historiques dans l'onglet Analyse. Le chargement reste en lecture seule ; aucun résultat passé ni fichier source n'est modifié. Le rendu navigateur réel reste à tester.
- Le rendu affiche la saison et le nombre de matchs, mais pas la date `generated_at_utc`. L'indicateur de fraîcheur reste à définir/valider.
- Aucun test navigateur réel desktop/mobile n'a été exécuté dans cet audit.

**Conclusion mise à jour :** le raccordement technique du JSON à l'onglet Analyse existe déjà dans `scripts/display/matches.js`. Il ne faut pas le réimplémenter. Les travaux restants portent sur la validation de bout en bout dès que des matchs futurs réels seront publiés, le contrôle de fraîcheur, les états d'erreur/absence et les tests desktop/mobile, en conservant la maquette actuelle.

## Checklist d'avancement

### Étape 1 — production des statistiques
- [x] Décision : saison complète sélectionnée par compétition.
- [x] Décision : isoler les matchs par compétition.
- [x] Générateur `src/pronofoot/season_stats.py` présent.
- [x] Filtrage des statuts terminés.
- [x] Exclusion des scores invalides et des identités manquantes.
- [x] Déduplication par identifiant de match lorsqu'il est disponible.
- [x] Tests unitaires présents pour les seuils, saisons, compétitions, scores et doublons.
- [x] JSON généré et versionné.
- [x] Cohérence interne du snapshot contrôlée.
- [x] Recalcul indépendant effectué sur 12/12 compétitions (1 780 matchs, 272 équipes, aucun écart).
- [x] Étendre le recalcul indépendant aux quatre sources restantes : Premier League, La Liga, MLS et J1 League (1 068 matchs, 90 équipes, aucun écart).
- [ ] Vérifier la sélection de saison sur les formats de saison atypiques et les saisons interrompues.
- [x] Le rapport qualité du snapshot indique `matches_missing_id = 0` ; le recalcul indépendant confirme 0 identifiant manquant sur les douze sources.

### Étape 2 — publication et interface
- [x] Étape de génération ajoutée au workflow PitchAPI.
- [x] Ajout de `season-goals.json` aux fichiers versionnés par le workflow.
- [x] Copie prévue vers `public-site/data/season-goals.json`.
- [x] Vérifier le fichier réellement publié : SHA identique au JSON moteur.
- [x] Identifier le point d'entrée : `scripts/display/matches.js`, chargé par `index.html`.
- [x] Vérifier le chargement production du JSON, l'indexation compétition/équipes et le rendu dans l'onglet `Analyse & IA`.
- [x] Vérifier la sélection de la compétition du match et le rapprochement des équipes par identifiant stable.
- [x] Vérifier dans le code les états de données absentes et l'interception des erreurs de chargement.
- [x] Contrôler les identifiants des 136 matchs de démonstration : les deux équipes de chaque match existent dans le JSON de la compétition/saison correspondante.
- [ ] Tester le rendu de bout en bout avec un vrai match futur en mode production (aucun match futur publié actuellement).
- [ ] Vérifier/afficher la date de fraîcheur `generated_at_utc`.
- [x] Mode test : charger aussi les statistiques de saison pour consultation ; modification effectuée dans le dépôt d'interface le 10 novembre 2026. Le mode test est documenté comme strictement en lecture seule.
- [ ] Tester le rendu sur ordinateur et mobile sans modifier la maquette validée.

### Étape 3 — préparation de la prédiction
- [ ] Définir précisément les variables d'entrée de la prédiction du total de buts.
- [ ] Distinguer les statistiques descriptives des probabilités prédictives.
- [ ] Définir une méthode de référence (par exemple Poisson) et les contrôles de calibration avant toute recommandation.
- [ ] Ajouter des tests de non-fuite temporelle : aucune donnée postérieure à la date du match analysé.
- [ ] Documenter les seuils minimaux de données et les cas NO BET / données insuffisantes.

## Points de vigilance techniques

1. Le choix de la dernière saison utilise `_season_key`, qui trie principalement sur les chiffres de l'année de début. Tester explicitement les compétitions dont les libellés de saison ne suivent pas le format habituel.
2. La génération lit les fichiers de matchs normalisés et dépend donc de leur fraîcheur et de leur qualité.
3. Les marchés sont des fréquences de total de buts du match observées dans les matchs de chaque équipe ; leur présentation doit conserver ce sens.
4. Le JSON contient des statistiques descriptives, pas les probabilités d'un match à venir, pas de cotes et pas de value betting.
5. Le README moteur a été corrigé le 10 novembre 2026 : il annonce désormais 12 compétitions configurées.
6. Le workflow Python est documenté dans [workflow-tests-python.md](workflow-tests-python.md). Il valide la suite automatisée, mais ne remplace pas les contrôles de données externes ni un test navigateur.

## Références du dépôt

- `src/pronofoot/season_stats.py`
- `tests/test_season_stats.py`
- `data/processed/season-goals.json`
- Workflow PitchAPI : génération, commit et publication de `season-goals.json`
- Interface : `SamSEILLER/PronoFoot-AI-interface/index.html`

## Journal de suivi — 10 novembre 2026

### Clarification des libellés des marchés

**Dépôt modifié :** `SamSEILLER/PronoFoot-AI-interface`  
**Fichier :** `scripts/display/matches.js`

Modifications appliquées :
- Les marchés Over 0.5, 1.5, 2.5 et 3.5 affichent désormais le suffixe « — Buts du match ».
- Under 2.5 affiche également « — Buts du match ».
- Ajout de « Under 3.5 — Buts du match » dans les statistiques affichées.
- Les statistiques individuelles sont explicitement préfixées par le nom de l'équipe : « {équipe} : matchs sans but marqué » et « {équipe} : matchs avec 2 buts ou plus ».
- Under 3.5 est calculé côté interface par complément de Over 3.5 : matchs joués moins matchs Over 3.5. Le calcul n'est effectué que si le compteur Over 3.5 est entier, compris entre zéro et le nombre de matchs joués, et possède le même dénominateur.
- Aucun changement du générateur Python, du JSON historique, des formules existantes ou de la maquette.

**Commit interface :** `4833dffb84c926d6bb2d78154097cefd5cf18824`

**Tests :** modification enregistrée sur `main`. Le contrôle automatisé et le rendu navigateur desktop/mobile restent à effectuer. La validation visuelle n'est donc pas encore déclarée terminée.

