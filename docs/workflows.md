# Workflows GitHub Actions

La synchronisation des matchs peut être lancée manuellement ou automatiquement chaque jour à 02:00, heure de Paris.

## Vue d'ensemble

| Workflow | Déclenchement | Fonction |
|---|---|---|
| Audit catalogue PitchAPI | Manuel | Vérifie le catalogue et les correspondances des compétitions |
| Synchronisation quotidienne des matchs PitchAPI | Manuel et quotidien | Met à jour les matchs passés et, si `match_futur` est activé, les matchs à venir |

## 1. Configuration

Dans `config/competitions.json` :

- `match_futur: true` active la récupération des rencontres à venir.
- `match_futur: false` désactive les appels PitchAPI `upcoming`. Les fichiers futurs existants sont conservés, pas supprimés.

Aucun nouveau fournisseur ni endpoint n'est ajouté. Le client PitchAPI existant utilise les statuts `played` et `upcoming`.

## 2. Classement et stockage

- Matchs passés : `data/raw/pitchapi/{slug}/{season}.json` et `data/processed/matches/{slug}.json`.
- Matchs futurs bruts : `data/raw/pitchapi_future/{slug}/{season}.json`.
- Matchs futurs normalisés : `data/processed/matches_future/{slug}.json`.
- Rapport : `data/processed/collection_report.json`.

Chaque match normalisé porte `match_category` avec la valeur `past` ou `future`. Les identifiants fournisseur `provider_match_id` servent à dédupliquer les rencontres.

Le flux PitchAPI `played` est la source d'autorité pour le transfert vers l'historique. Lorsqu'un identifiant apparaît dans ce flux, le match est actualisé dans le fichier passé et retiré du fichier futur. Un match futur absent du flux `upcoming` n'est pas supprimé automatiquement : il peut avoir été reporté, suspendu ou temporairement omis par le fournisseur. Cela évite de le perdre sur la seule base de sa date.

## 3. Planification quotidienne à 02:00 Europe/Paris

GitHub Actions planifie ses événements en UTC. Le workflow est donc déclenché à 00:00 et 01:00 UTC, puis vérifie le fuseau `Europe/Paris`. Une seule exécution passe le contrôle à 02:00 heure locale, été comme hiver.

GitHub peut retarder le démarrage des événements planifiés en période de forte charge ; 02:00 est l'horaire demandé, sans garantie d'exécution à la minute exacte. Le workflow reste également lançable manuellement depuis l'onglet Actions.

## 4. Étapes de synchronisation

1. Lire `config/competitions.json` et valider les 11 compétitions.
2. Sélectionner les trois saisons les plus récentes disponibles.
3. Pour chaque saison, récupérer `status=played`, mettre à jour les fichiers historiques et collecter les IDs confirmés.
4. Si `match_futur=true`, récupérer `status=upcoming`, actualiser les fichiers futurs et retirer uniquement les IDs également confirmés dans le flux `played`.
5. Écrire le rapport, vérifier les changements et versionner les JSON sur `main`.

## 5. Secret et permissions

Le workflow utilise le secret GitHub Actions `PITCHAPI_KEY`. Sa valeur doit rester dans **Settings → Secrets and variables → Actions**. Ne jamais la copier dans le code, les logs ou une conversation.

Le workflow dispose de `contents: write` pour versionner les JSON. Le groupe de concurrence empêche deux synchronisations de se chevaucher.

## 6. Contrôles après exécution

- Vérifier le statut du job.
- Consulter `data/processed/collection_report.json`.
- Vérifier les nombres `played_matches`, `future_matches` et `moved_from_future`.
- Vérifier le commit créé sur `main`.
- Si une compétition est ignorée ou en échec, consulter les logs avant de considérer la synchronisation complète.

GitHub Actions conserve aussi un artifact de diagnostic pendant 30 jours ; le stockage permanent reste constitué des fichiers JSON versionnés dans `main`.
