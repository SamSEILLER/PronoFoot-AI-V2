# Workflows GitHub Actions

Ce document décrit les workflows réellement présents dans `.github/workflows/` et la manière de les utiliser.

## 1. Vue d'ensemble

| Workflow GitHub Actions | Déclenchement | Effet |
|---|---|---|
| **Synchronisation quotidienne des matchs PitchAPI** | Automatique chaque jour à 02:00 (Europe/Paris) et manuel | Récupère les matchs passés et, si activé, les matchs à venir ; met à jour les JSON et les commit sur `main` |
| **Audit catalogue PitchAPI** | Manuel uniquement | Vérifie le catalogue et les correspondances des compétitions ; publie les rapports en artifact sans modifier `main` |

Le stockage historique est déjà initialisé dans `main`. Le workflow de bootstrap ponctuel n'est donc plus nécessaire.

## 2. Synchronisation quotidienne des matchs PitchAPI

Fichier : `.github/workflows/pitchapi-historical.yml`

### Déclenchement manuel

Pour lancer une synchronisation sans attendre l'horaire quotidien :

1. Ouvrir l'onglet **Actions** du dépôt GitHub.
2. Sélectionner **Synchronisation quotidienne des matchs PitchAPI**.
3. Cliquer sur **Run workflow**.
4. Choisir la branche `main`.
5. Confirmer avec **Run workflow**.
6. Ouvrir l'exécution créée et attendre la fin du job.

Le lancement manuel exécute immédiatement la synchronisation, sans contrôle de l'horaire.

### Déclenchement automatique

Le workflow vise **02:00, heure de Paris**, tous les jours. GitHub Actions utilise UTC ; deux déclencheurs couvrent les deux périodes de l'année :

- 00:00 UTC lorsque Paris est à l'heure d'été (UTC+2) ;
- 01:00 UTC lorsque Paris est à l'heure d'hiver (UTC+1).

Un contrôle dans le workflow vérifie le fuseau `Europe/Paris` et ne laisse passer que l'exécution correspondant à 02:00 locale. L'autre exécution planifiée s'arrête sans appeler PitchAPI.

GitHub peut retarder les événements planifiés en période de forte charge : 02:00 est l'horaire cible, pas une garantie de démarrage à la minute exacte.

### Ce que fait la synchronisation

1. Récupère la branche `main`, avec les JSON déjà versionnés.
2. Lit `config/competitions.json` et vérifie les correspondances avec le catalogue PitchAPI.
3. Sélectionne jusqu'aux trois saisons les plus récentes disponibles pour chaque compétition.
4. Récupère les rencontres `status=played`, met à jour les réponses brutes et fusionne les matchs normalisés dans l'historique.
5. Si `match_futur=true`, récupère également `status=upcoming` et actualise les fichiers du calendrier futur.
6. Écrit le rapport, contrôle les changements puis commit et push les JSON modifiés sur `main`.
7. Publie un artifact de diagnostic conservé 30 jours.

La fusion se fait avec `provider_match_id` : une rencontre déjà connue est actualisée, une nouvelle rencontre est ajoutée. Les saisons et matchs existants qui ne sont pas renvoyés lors d'une collecte ne sont pas supprimés.

### Activer ou désactiver les matchs futurs

Dans `config/competitions.json` :

- `"match_futur": true` : collecte les statuts `played` et `upcoming` ;
- `"match_futur": false` : collecte uniquement `played`.

Désactiver ce paramètre ne supprime pas les fichiers futurs déjà enregistrés. La collecte future reprendra si le paramètre repasse à `true`.

### Classement des rencontres

Les fichiers sont séparés selon leur catégorie :

- Matchs passés bruts : `data/raw/pitchapi/{slug}/{season}.json`.
- Matchs passés normalisés : `data/processed/matches/{slug}.json`.
- Matchs futurs bruts : `data/raw/pitchapi_future/{slug}/{season}.json`.
- Matchs futurs normalisés : `data/processed/matches_future/{slug}.json`.

Le flux PitchAPI `played` est la référence pour le passage vers l'historique. Lorsqu'un ID est présent dans `played`, la rencontre est actualisée dans l'historique et retirée du fichier futur. La date de coup d'envoi initiale ne suffit pas à elle seule : un match reporté ou retardé reste futur tant que PitchAPI ne le confirme pas dans `played`.

Une rencontre absente du flux `upcoming` n'est pas supprimée sur ce seul motif. Elle est conservée jusqu'à confirmation dans `played`, afin de limiter les pertes en cas de report ou d'omission temporaire du fournisseur.

Chaque objet normalisé porte `match_category` (`past` ou `future`) et `provider_match_id`.

### Rapport et vérifications après exécution

Le rapport principal est `data/processed/collection_report.json`. Pour chaque compétition et saison, consulter notamment :

- `mapping_status` et `status` : résultat de la résolution et de la collecte ;
- `played_matches` : nombre de matchs renvoyés par le flux historique ;
- `future_matches` : nombre de matchs renvoyés par le flux futur, ou `null` si la collecte future est désactivée ;
- `moved_from_future` : nombre d'IDs retirés du fichier futur parce qu'ils ont été confirmés dans `played`.

Après le job, vérifier :
1. que le job est terminé avec le statut **Success** ;
2. que les 11 compétitions ont été collectées, sans statut `skipped` ;
3. que le rapport et les fichiers attendus sont présents ;
4. qu'un commit de données a été créé sur `main`, si des fichiers ont changé.

Si aucun fichier n'a changé, le workflow peut réussir sans créer de commit.

## 3. Audit catalogue PitchAPI

Fichier : `.github/workflows/pitchapi-catalogue-audit.yml`

Ce workflow est **manuel uniquement** et ne modifie pas les fichiers versionnés dans `main`.

Pour le lancer :

1. Ouvrir l'onglet **Actions**.
2. Sélectionner **Audit catalogue PitchAPI**.
3. Cliquer sur **Run workflow**, choisir `main`, puis confirmer.
4. Attendre la fin du job.
5. Télécharger l'artifact `pitchapi-catalogue-audit` depuis la page de l'exécution.

L'artifact contient, lorsqu'ils ont été produits :

- `league_catalogue.json` : réponse brute du catalogue PitchAPI ;
- `league_catalogue_audit.json` : rapport de comparaison avec les compétitions configurées.

L'artifact est conservé 30 jours. Cet audit sert à contrôler les IDs, noms, pays et compétitions disponibles ; il ne lance pas la collecte des matchs.

## 4. Secret et permissions

Les deux workflows utilisent le secret GitHub Actions `PITCHAPI_KEY`. Il doit être configuré dans **Settings → Secrets and variables → Actions**.

- Ne jamais écrire la clé dans un fichier du dépôt.
- Ne jamais la transmettre dans une conversation ou l'afficher dans les logs.
- La synchronisation possède la permission `contents: write` pour committer les données.
- L'audit catalogue utilise uniquement `contents: read` et publie ses résultats comme artifact.

La synchronisation utilise un groupe de concurrence pour éviter que deux exécutions de collecte se chevauchent.

## 5. Stockage permanent et artifacts

Les fichiers JSON dans `data/` versionnés sur `main` constituent le stockage permanent. Les artifacts GitHub Actions sont uniquement des copies de diagnostic temporaires, conservées 30 jours.

Aucun ZIP d'historique n'est à importer : les fichiers historiques existants sont déjà présents directement dans l'arborescence du dépôt.
