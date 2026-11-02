# PronoFoot-AI-V2

Socle initial de collecte et de normalisation des historiques de matchs de football via Pitch API.

## Périmètre V1

- 11 compétitions configurées.
- Jusqu'aux trois dernières saisons réellement disponibles par compétition.
- Niveau 1 uniquement : historiques de matchs.
- Conservation intégrale des réponses brutes et production de données normalisées.
- Pas de statistiques détaillées, compositions, événements ni appels à d'autres fournisseurs.

La disponibilité des saisons et les identifiants fournisseur doivent être vérifiés dans le catalogue Pitch API. Une absence de données ne doit jamais être interprétée comme une saison vide ou une couverture complète.

## Prérequis et installation

Python 3.11 ou supérieur.

```bash
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell : .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Copier `.env.example` vers `.env`, puis renseigner les paramètres Pitch API après confirmation de son mode d'authentification et de son URL. Ne jamais committer `.env` ni partager la clé dans le code.

## Configuration

Les 11 compétitions sont listées dans `config/competitions.json`. Les slugs sont des identifiants de configuration issus de l'ancien projet ; ils ne sont pas présumés être les identifiants internes Pitch API. Le mapping réel devra être résolu à partir du catalogue fournisseur.

## Données

- `data/raw/pitchapi/{competition_id}/{season}.json` : réponse brute intégrale du fournisseur, avec métadonnées de collecte.
- `data/processed/matches/{competition_id}.json` : matchs normalisés et référence au fichier brut.

Les données générées sont ignorées par Git. Les répertoires contiennent uniquement des fichiers `.gitkeep` dans le dépôt.

## État technique

Le socle de code est initialisé, mais aucune collecte réelle n'est lancée automatiquement. Avant activation, il faut confirmer l'URL de base, l'authentification, le schéma du catalogue et les routes actuellement documentées par Pitch API. Les routes historiques observées dans l'ancien projet sont des pistes, pas une validation du contrat actuel.

## Tests

```bash
pytest
```
