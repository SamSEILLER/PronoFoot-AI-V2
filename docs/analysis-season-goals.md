# Analyse — statistiques de buts par compétition et saison

> État au 9 novembre 2026. Cette page documente l'étape 1 de l'onglet **Analyse**. Elle décrit l'existant et les contrôles restant à faire ; elle ne constitue pas une validation de bout en bout.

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
- `generated_at_utc` : `2026-11-09T20:50:54Z`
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

Données réellement lues dans le dépôt au 9 novembre 2026 :
- 12 compétitions présentes dans le JSON ; 272 entrées équipe.
- 1 780 matchs comptabilisés sur 9 406 enregistrements scannés.
- 12 compétitions sur 12 configurées ont des données.
- 7 626 enregistrements exclus car hors de la dernière saison sélectionnée.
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

## Raccordement à l'interface : constat

Le dépôt d'interface est séparé : `SamSEILLER/PronoFoot-AI-interface`.

- Le README du dépôt décrit les pages Matchs à venir, Historique et Classement, et indique que les données publiques sont servies depuis le dépôt d'interface.
- Dans le `index.html` examiné, des règles CSS `.season-goals-analysis`, `.season-goals-meta`, `.season-goals-grid` et `.season-goals-team` existent.
- En revanche, aucune référence à `season-goals.json`, aucun chargement de `data/season-goals.json` et aucun accès JavaScript identifiable au JSON n'ont été retrouvés dans ce fichier lors de cet audit.

**Conclusion provisoire :** le JSON est généré et publié par le workflow moteur ; son raccordement effectif au rendu de l'interface n'est pas démontré. La présence de CSS seule ne prouve pas que les données sont chargées ou affichées. Il faut vérifier les autres fichiers/points d'entrée éventuels du site et, si nécessaire, ajouter le chargement et le rendu dans une intervention distincte après validation de cet audit.

## Contrôle automatisé du moteur

Le workflow GitHub Actions **Tests Python** exécute la suite pytest sur les pushes vers `main`, les pull requests ciblant `main` et sur lancement manuel. Il utilise Python 3.11, installe `.[dev]`, exécute `python -m pytest -q` puis `git diff --check`. Ce contrôle valide les tests automatisés présents, mais ne prouve ni l'exactitude des données externes ni l'intégration complète à l'interface. Le détail, les limites et la lecture des résultats sont documentés dans [Workflow GitHub Actions — Tests Python](workflow-tests-python.md).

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
- [ ] Vérifier la justesse des agrégats en recalcul indépendant depuis les matchs sources.
- [ ] Vérifier la sélection de saison sur les formats de saison atypiques et les saisons interrompues.
- [ ] Vérifier l'absence d'identifiants de match manquants dans les données sources ; sans identifiant, la déduplication ne peut pas agir.

### Étape 2 — publication et interface
- [x] Étape de génération ajoutée au workflow PitchAPI.
- [x] Ajout de `season-goals.json` aux fichiers versionnés par le workflow.
- [x] Copie prévue vers `public-site/data/season-goals.json`.
- [ ] Vérifier le fichier réellement publié dans `SamSEILLER/PronoFoot-AI-interface/data/season-goals.json`.
- [ ] Identifier le point d'entrée réel de l'onglet Analyse et confirmer le composant de rendu.
- [ ] Implémenter/valider le chargement du JSON côté interface.
- [ ] Vérifier la sélection de la compétition du match et le rapprochement des équipes par identifiant stable.
- [ ] Vérifier l'état vide, les données manquantes, les erreurs HTTP/JSON et l'indicateur de fraîcheur.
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
5. Le README moteur annonce actuellement 11 compétitions configurées, tandis que le snapshot observé en contient 12 : cette documentation générale est à réconcilier.
6. Le contrôle de statut CI du commit de génération ne retournait aucun statut dans la vérification consultée ; cela ne suffit pas à conclure que les tests ont échoué ou réussi. Il faudra consulter l'exécution du workflow concerné.

## Références du dépôt

- `src/pronofoot/season_stats.py`
- `tests/test_season_stats.py`
- `data/processed/season-goals.json`
- Workflow PitchAPI : génération, commit et publication de `season-goals.json`
- Interface : `SamSEILLER/PronoFoot-AI-interface/index.html`
