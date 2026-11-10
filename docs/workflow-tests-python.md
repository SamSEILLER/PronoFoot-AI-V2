# Workflow GitHub Actions — Tests Python

> Documentation du workflow `.github/workflows/tests.yml`. État vérifié le 10 novembre 2026.

## Objectif

Le workflow **Tests Python** exécute automatiquement la suite de tests du moteur PronoFoot-AI V2. Il sert de garde-fou contre les régressions lorsqu'un changement est poussé sur `main` ou proposé par pull request.

Un résultat vert signifie que les tests présents dans le dépôt passent dans l'environnement CI défini ici. Il ne certifie pas à lui seul l'exactitude des données externes, la disponibilité des fournisseurs, ni le bon fonctionnement complet de l'application en production.

## Déclencheurs

Le workflow est déclenché par :

- un `push` sur la branche `main` ;
- une pull request ciblant `main` ;
- un lancement manuel via `workflow_dispatch` dans GitHub Actions.

Le workflow utilise une concurrence par référence Git. Lorsqu'une nouvelle exécution du même groupe démarre, l'exécution précédente peut être annulée (`cancel-in-progress: true`) afin d'éviter de consommer inutilement des ressources sur un commit devenu obsolète.

## Environnement et étapes

Le job `pytest` s'exécute sur `ubuntu-latest`, avec un délai maximal de 10 minutes.

1. **Récupération du dépôt** — `actions/checkout@v4` récupère le commit à tester.
2. **Installation de Python** — `actions/setup-python@v5` configure Python 3.11 et active le cache pip.
3. **Installation du projet** — mise à niveau de pip puis installation de `.[dev]` depuis `pyproject.toml`. Cela installe le projet, ses dépendances et pytest.
4. **Tests automatisés** — `python -m pytest -q` exécute les tests présents dans le dossier `tests/`.
5. **Contrôle du diff** — `git diff --check` recherche les erreurs de whitespace dans les changements du checkout. Dans un checkout CI propre, ce contrôle ne remplace pas une revue de code ni une analyse statique complète.

Permissions déclarées : `contents: read`. Le workflow de tests n'a pas besoin d'écrire dans le dépôt.

## Périmètre fonctionnel couvert

La couverture réelle dépend des tests présents dans le dépôt à la date d'exécution. La suite comprend notamment des tests portant sur :

- la collecte et le filtrage des matchs ;
- les dates, les fuseaux horaires et les fenêtres de collecte ;
- l'association des compétitions et des équipes ;
- la collecte simulée et la conservation des marchés/cotes Unibet ;
- la production de statistiques saisonnières et les contrôles de qualité associés.

Les tests utilisent fréquemment des fichiers temporaires et des clients simulés. Ils vérifient alors le comportement du code sans nécessairement appeler PitchAPI ou Odds-API.io en direct. Il ne faut donc pas interpréter un test simulé comme une validation de la disponibilité ou de l'exactitude actuelle du fournisseur externe.

## Lire le résultat

- **Success** : toutes les étapes du job ont réussi, notamment la suite pytest et le contrôle du diff.
- **Failure** : au moins une étape a échoué. Ouvrir le job, puis l'étape en échec, lire le nom du test et l'assertion fautive.
- **Cancelled** : l'exécution a été annulée, notamment si une exécution plus récente du même groupe a démarré. Ce n'est pas un résultat de tests réussi.
- **Skipped** : une étape non exécutée à cause d'une condition ou de l'échec d'une étape précédente n'est pas validée.

Le résumé pytest indique généralement le nombre de tests réussis, échoués ou ignorés. Un seul test échoué suffit à faire échouer le job.

## Limites à garder en tête

Le workflow ne garantit pas :

- l'exactitude des scores et des horaires fournis par les sources externes ;
- l'exhaustivité de l'historique ou des compétitions ;
- le bon fonctionnement des clés API ou des quotas en production ;
- l'intégration de bout en bout entre le dépôt moteur et le dépôt d'interface ;
- la justesse prédictive d'un modèle de buts ou la rentabilité d'un pari.

Il ne réalise pas non plus automatiquement de tests navigateur, de tests visuels desktop/mobile, de tests de performance, de validation statistique hors échantillon ni de contrôle de calibration des probabilités.

## Bonnes pratiques de maintenance

- Ajouter ou adapter un test lorsqu'un comportement métier est modifié.
- Préférer des tests déterministes avec données simulées pour les règles internes.
- Réserver les appels réels aux fournisseurs à des contrôles d'intégration distincts et maîtrisés.
- Ne pas modifier une assertion uniquement pour rendre le workflow vert : vérifier d'abord le contrat fonctionnel attendu.
- Pour une modification touchant un fournisseur de cotes, distinguer clairement le test de la logique réelle de collecte. Les fixtures de test peuvent être corrigées indépendamment sans modifier le collecteur.
- Consulter le log complet du job avant de conclure qu'un défaut se trouve dans le code de production.

## Fichier de référence

- Workflow : `.github/workflows/tests.yml`
- Configuration des tests : `pyproject.toml`
- Tests : `tests/`
- Page GitHub Actions : [Actions — PronoFoot-AI-V2](https://github.com/SamSEILLER/PronoFoot-AI-V2/actions)
