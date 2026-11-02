# Workflows GitHub Actions

Les workflows de collecte sont déclenchés manuellement. Aucun cron quotidien n'est configuré.

## Vue d'ensemble

| Workflow | Déclenchement | Fonction |
|---|---|---|
| Audit catalogue PitchAPI | Manuel | Vérifie le catalogue et les correspondances des compétitions |
| Initialiser le stockage historique PitchAPI | Manuel, une seule fois | Importe la collecte validée du 2 novembre 2026 dans les dossiers versionnés |
| Collecte historique PitchAPI | Manuel | Met à jour les historiques existants et commit les JSON sur `main` |

## 1. Initialisation du stockage permanent

### Pourquoi cette étape ?

La collecte du 2 novembre 2026 a réussi pour les 11 compétitions et produit 8 172 matchs normalisés, 32 fichiers bruts, 11 fichiers normalisés et un rapport. Ces fichiers sont encore dans l'artifact GitHub Actions `pitchapi-historical-data` du run `41427858403`. Le workflow de bootstrap les importe directement dans l'arborescence du dépôt, sans ZIP versionné.

### Lancement

1. Ouvrir [le workflow d'initialisation](https://github.com/SamSEILLER/PronoFoot-AI-V2/actions/workflows/pitchapi-history-bootstrap.yml).
2. Cliquer sur **Run workflow**.
3. Choisir la branche `main`.
4. Confirmer avec **Run workflow**.
5. Attendre la fin du job et vérifier qu'il est réussi.
6. Vérifier dans `main` la présence des dossiers `data/raw/pitchapi/`, `data/processed/matches/` et du rapport.

Le workflow télécharge l'artifact de la collecte existante. Il contrôle les 32 fichiers bruts, les 11 fichiers normalisés, les 11 compétitions au statut `collected` et le total de 8 172 matchs avant d'effectuer un commit. Si les contrôles échouent, aucun commit n'est effectué.

Cette initialisation est à exécuter avant la prochaine collecte ordinaire. Elle peut être relancée sans créer un commit vide si les données sont déjà présentes.

## 2. Collecte historique PitchAPI

### Périmètre

Le workflow exécute `python -m pronofoot.cli`. Le programme :
1. lit `config/competitions.json` ;
2. récupère le catalogue PitchAPI et valide les IDs configurés ;
3. sélectionne jusqu'aux trois saisons les plus récentes disponibles ;
4. demande les matchs avec le statut `played` ;
5. écrit les réponses brutes dans `data/raw/pitchapi/{slug}/{season}.json` ;
6. normalise les matchs et les fusionne dans `data/processed/matches/{slug}.json` par `provider_match_id` ;
7. écrit `data/processed/collection_report.json`.

Le workflow commence par récupérer `main`, ce qui restaure les JSON déjà versionnés. Les saisons non collectées ne sont pas supprimées. Le fichier brut d'une saison collectée est actualisé avec la réponse la plus récente. Les matchs normalisés existants sont conservés ou actualisés par identifiant.

### Lancement

1. Ouvrir [le workflow de collecte](https://github.com/SamSEILLER/PronoFoot-AI-V2/actions/workflows/pitchapi-historical.yml).
2. Cliquer sur **Run workflow**.
3. Choisir la branche `main`.
4. Confirmer avec **Run workflow**.
5. Vérifier que le job est réussi et que le rapport indique `collected` pour les 11 compétitions.

Après une collecte réussie, les changements de données sont commités automatiquement sur `main`. Un artifact de diagnostic est également publié avec une rétention de 30 jours ; il ne remplace pas le stockage versionné.

### Secret requis

Le workflow utilise le secret GitHub Actions `PITCHAPI_KEY`. Sa valeur doit rester dans les paramètres du dépôt, dans **Settings → Secrets and variables → Actions**. Ne jamais la copier dans le code, les logs ou une conversation.

### Permissions et concurrence

Le workflow utilise `contents: write` pour committer les fichiers de données sur `main`. Le groupe de concurrence empêche deux collectes historiques ou un bootstrap de s'exécuter simultanément. Le commit est poussé avec le compte `github-actions[bot]`.

## 3. Audit catalogue PitchAPI

L'audit catalogue reste manuel et indépendant de la collecte historique. Il récupère le catalogue, vérifie les correspondances configurées et publie ses résultats comme artifact GitHub Actions. Il ne modifie pas les données historiques ni la configuration.

Le secret `PITCHAPI_KEY` est également requis.

## 4. Vérification et diagnostic

Après une collecte :
- vérifier le statut du job ;
- examiner les logs de l'étape de collecte ;
- consulter `data/processed/collection_report.json` ;
- confirmer que chaque compétition a le statut `collected` ;
- vérifier le commit de données dans l'historique de `main`.

Un rapport peut contenir une collecte partielle si une compétition échoue après le traitement des précédentes. Un job en échec ne doit donc pas être présenté comme une collecte complète.

| Symptôme | Vérification |
|---|---|
| Erreur d'authentification | Vérifier la présence du secret `PITCHAPI_KEY`, sans divulguer sa valeur |
| ID absent du catalogue | Vérifier le catalogue réel ; ne pas inventer ou substituer un ID |
| Collecte partielle | Lire le rapport et les logs pour identifier les compétitions non collectées |
| Échec du push | Vérifier les permissions `contents: write` et la protection de la branche `main` |
| Bootstrap impossible | Vérifier que l'artifact du run `41427858403` est encore disponible |

## 5. Règles de maintenance

- Conserver les workflows manuels tant qu'un besoin de planification n'a pas été validé.
- Ne jamais exposer `PITCHAPI_KEY`.
- Ne pas supprimer automatiquement les anciennes saisons.
- Garder les réponses brutes et les données normalisées dans des dossiers distincts.
- Vérifier le rapport et le commit avant de déclarer une collecte complète.
