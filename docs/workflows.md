# Workflows GitHub Actions

Cette page décrit les automatisations réellement présentes dans le dépôt. Elle doit être mise à jour à chaque ajout ou modification d'un workflow.

## Vue d'ensemble

| Workflow | Fichier | Déclenchement | Fonction |
|---|---|---|---|
| Audit catalogue PitchAPI | `.github/workflows/pitchapi-catalogue-audit.yml` | Manuel (`workflow_dispatch`) | Exporter le catalogue des ligues et contrôler les correspondances configurées |
| Collecte historique PitchAPI | `.github/workflows/pitchapi-historical.yml` | Manuel (`workflow_dispatch`) | Récupérer les matchs terminés des saisons configurées |

Aucun déclenchement planifié quotidien n'est actuellement configuré.

## 1. Audit catalogue PitchAPI

### Objectif

Cet audit examine le catalogue réel fourni par PitchAPI avant et après la configuration des correspondances des 11 compétitions. Il ne télécharge aucun historique de matchs, ne modifie pas la configuration et n'écrit aucune donnée sur `main`.

Le programme :

1. lit les compétitions de `config/competitions.json` ;
2. appelle uniquement `GET /v1/leagues` ;
3. conserve la réponse fournisseur complète ;
4. extrait pour chaque ligue son ID, son nom, son `country_code` et ses saisons ;
5. valide chaque correspondance configurée en contrôlant l'ID fournisseur, le nom (ou un alias explicite) et le code pays ;
6. calcule des suggestions indicatives de similarité pour faciliter les diagnostics ;
7. publie les fichiers sous forme d'artifact GitHub Actions.

Les suggestions de similarité ne déterminent jamais un ID. Lorsqu'un `provider_id` est configuré, il est utilisé uniquement si l'ID existe et si le nom et le code pays concordent. Un désaccord entraîne un statut explicite et la compétition n'est pas collectée.

### Correspondances configurées

Les 11 IDs ont été relevés dans le catalogue brut PitchAPI de l'audit du 2 novembre 2026. Les alias couvrent les différences de libellé entre le projet et le fournisseur.

| Compétition | ID PitchAPI | Code pays |
|---|---|---|
| Premier League | `l_4WFCIZ` | `ENG` |
| Bundesliga | `l_1Isor4` | `GER` |
| La Liga | `l_0ErfuF` | `ESP` |
| Serie A | `l_0ALvwF` | `ITA` |
| Ligue 1 | `l_3FJFUl` | `FRA` |
| Ligue 2 | `l_0275VP` | `FRA` |
| Belgian Pro League | `l_2L6d1F` | `BEL` |
| Primeira Liga | `l_4QexZg` | `POR` |
| MLS | `l_0eg6C9` | `USA` |
| Ligue des champions UEFA | `l_0bfbkO` | `INT` |
| Ligue Europa UEFA | `l_38d9HA` | `INT-2` |

Les saisons disponibles sont relues à chaque appel du catalogue. La configuration demande au maximum les trois plus récentes ; si le fournisseur en propose moins, seules celles disponibles sont demandées.

### Déclencher manuellement

1. Ouvrir [Actions du dépôt](https://github.com/SamSEILLER/PronoFoot-AI-V2/actions/workflows/pitchapi-catalogue-audit.yml).
2. Sélectionner **Audit catalogue PitchAPI**.
3. Cliquer sur **Run workflow**.
4. Choisir la branche `main`.
5. Confirmer avec **Run workflow**.

### Secret requis

Le workflow utilise le secret GitHub Actions `PITCHAPI_KEY`. Sa valeur ne doit jamais être copiée dans le dépôt, les logs ou une conversation.

### Résultats

L'artifact **pitchapi-catalogue-audit** contient :

- `data/raw/pitchapi/league_catalogue.json` : réponse brute complète de `GET /v1/leagues` ;
- `data/processed/league_catalogue_audit.json` : catalogue structuré, correspondances validées et suggestions indicatives.

La rétention de l'artifact est de 30 jours. Les fichiers ne sont pas automatiquement ajoutés à `main`.

## 2. Collecte historique PitchAPI

### Objectif et périmètre

Le workflow lance `python -m pronofoot.cli`. Le programme :

1. lit `config/competitions.json` ;
2. récupère le catalogue des ligues PitchAPI ;
3. valide les IDs configurés avec le nom, les alias et le code pays ;
4. sélectionne jusqu'aux **3 dernières saisons disponibles** par compétition, selon `seasons_per_competition` ;
5. demande les matchs avec le statut `played` ;
6. sauvegarde les réponses brutes et les matchs normalisés ;
7. écrit un rapport de collecte.

La configuration actuelle contient 11 compétitions. Si une compétition propose moins de trois saisons disponibles, seules les saisons trouvées peuvent être collectées. Une correspondance invalide ou une compétition non collectée fait échouer le programme à la fin, même si les autres ont pu être traitées.

Ce workflow est une collecte historique. Il ne récupère pas les prochains matchs et ne réalise pas de mise à jour quotidienne incrémentale.

### Déclencher manuellement

1. Ouvrir la page [Actions du dépôt](https://github.com/SamSEILLER/PronoFoot-AI-V2/actions/workflows/pitchapi-historical.yml).
2. Sélectionner le workflow **Collecte historique PitchAPI**.
3. Cliquer sur **Run workflow**.
4. Choisir la branche `main`.
5. Confirmer avec **Run workflow**.

Le lancement est effectué par GitHub Actions. Aucun lancement depuis un environnement local n'est nécessaire.

### Secret requis

Le workflow transmet le secret GitHub Actions `PITCHAPI_KEY` à l'étape de collecte via une variable d'environnement du même nom.

Le secret doit être configuré dans les paramètres du dépôt, dans **Settings → Secrets and variables → Actions**. Sa valeur ne doit jamais être écrite dans le code, les fichiers de configuration, les logs ou cette documentation.

Si le secret est absent ou invalide, l'appel à PitchAPI échouera. Ne jamais copier sa valeur dans une issue ou une conversation.

### Étapes exécutées

Le workflow effectue les opérations suivantes :

1. récupération du dépôt avec `actions/checkout` ;
2. installation de Python 3.11 ;
3. installation du projet depuis `pyproject.toml` ;
4. exécution de `python -m pronofoot.cli` avec `PITCHAPI_KEY` ;
5. tentative de publication des fichiers générés comme artifact GitHub Actions.

Le job dispose d'une limite de 45 minutes. La concurrence est contrôlée pour éviter deux collectes historiques simultanées.

### Résultats et fichiers

Les sorties attendues sont :

- `data/raw/pitchapi/` : réponses fournisseur brutes, archivées par compétition et saison ;
- `data/processed/matches/` : matchs normalisés ;
- `data/processed/collection_report.json` : bilan de la collecte, statuts et chemins des fichiers produits.

Le workflow publie l'artifact **pitchapi-historical-data**, avec une rétention configurée à 30 jours. L'artifact est tenté même si l'étape précédente échoue (`if: always()`) afin de faciliter le diagnostic.

**Important :** publier un artifact GitHub Actions ne signifie pas que les fichiers de données sont automatiquement ajoutés à la branche `main`. Pour l'instant, les résultats sont récupérables depuis la page du run et son artifact.

### Vérifier une exécution

1. Ouvrir [Actions](https://github.com/SamSEILLER/PronoFoot-AI-V2/actions).
2. Ouvrir le run concerné.
3. Vérifier que le job `collect` est terminé avec le statut attendu.
4. Consulter les étapes pour identifier l'erreur éventuelle.
5. Télécharger l'artifact `pitchapi-historical-data`, s'il a été créé.
6. Examiner `collection_report.json` : chaque compétition doit avoir le statut `collected` pour considérer la collecte complète.

Un run en échec ne signifie pas nécessairement qu'aucune donnée n'a été récupérée : certaines compétitions peuvent avoir été sauvegardées avant l'erreur d'une compétition suivante.

### Problèmes fréquents

| Symptôme | Vérifications |
|---|---|
| Erreur d'authentification | Vérifier la présence et la validité du secret `PITCHAPI_KEY` dans les secrets Actions, sans divulguer sa valeur. |
| ID fournisseur absent du catalogue | Vérifier si PitchAPI a modifié son catalogue ou ses identifiants ; ne pas substituer un ID par similarité. |
| Nom ou code pays différent | Vérifier le libellé et le code retournés ; corriger la configuration seulement après vérification du catalogue réel. |
| Aucune saison disponible | Vérifier le catalogue retourné par PitchAPI et le format de ses saisons. |
| Erreur lors de la récupération d'une saison | Lire les logs de l'étape de collecte et vérifier le contrat réel de l'endpoint, la réponse et les limites du fournisseur. |
| Artifact absent ou incomplet | Vérifier les logs de l'étape de publication et les chemins réellement produits. L'étape utilise `if-no-files-found: warn`. |
| Collecte partielle | Examiner `collection_report.json` et les logs ; les compétitions déjà traitées peuvent avoir produit des fichiers. |

## 3. Workflow quotidien futur — non implémenté

Une automatisation quotidienne a été envisagée, mais elle ne fait pas partie du dépôt à ce jour. Elle ne doit pas être considérée comme active.

Le besoin envisagé est :

- exécution chaque jour à 02:00 ;
- récupération des résultats des deux jours précédents ;
- récupération des matchs des quatre jours suivants ;
- mise à jour incrémentale, sans relancer l'historique complet.

Avant de l'activer, il faudra concevoir un workflow séparé de la collecte historique, confirmer les endpoints et paramètres de dates réellement supportés par PitchAPI, définir la déduplication et les mises à jour de matchs, puis tester le comportement sur un périmètre limité. Aucun cron n'est configuré actuellement.

## 4. Règles de maintenance

- Conserver les audits et collectes manuels tant que leur fonctionnement réel n'a pas été validé.
- Ne pas ajouter de cron sans validation explicite.
- Ne jamais exposer `PITCHAPI_KEY`.
- Vérifier les logs et les rapports avant de déclarer un audit ou une collecte complet.
- Documenter ici chaque nouveau workflow : fichier, déclencheur, secret requis, étapes, sorties, rétention et procédure de diagnostic.
