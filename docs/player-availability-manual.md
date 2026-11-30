# Disponibilité des joueurs — workflow ChatGPT

## Principe

Le système conserve deux sources indépendantes :

- **PitchAPI** : données et instantanés collectés automatiquement par le module compositions existant.
- **ChatGPT** : recherches documentées sur les disponibilités, effectuées manuellement à partir du fichier exporté.

Une absence n'est jamais déduite d'une information manquante. Chaque fait ChatGPT doit contenir une URL source, un niveau de confiance et une date de vérification.

Les données ChatGPT ne remplacent pas les compositions officielles PitchAPI.

## Workflow GitHub Actions

Le workflow réel s'appelle **Disponibilités joueurs — ChatGPT** et se trouve dans :

`.github/workflows/player-availability-manual.yml`

Il est exécuté :
- automatiquement toutes les heures, à la minute 10 ;
- manuellement via **Actions → Disponibilités joueurs — ChatGPT → Run workflow** dans le dépôt moteur privé.

Le workflow :

1. Vérifie la présence du secret `INTERFACE_REPO_TOKEN`.
2. Récupère le fichier public `data/player-availability/completed.json` du dépôt `SamSEILLER/PronoFoot-AI-interface`, s'il existe.
3. Valide le JSON et importe les observations dans le moteur. L'import est idempotent : les observations déjà importées sont reconnues et ignorées, sans créer de doublons.
4. Génère `data/processed/player-availability/pending.json` pour les matchs dont le coup d'envoi se situe dans les 7 prochains jours.
5. Valide les fichiers JSON et les changements Git.
6. Publie sur `main` du dépôt moteur les données traitées modifiées.
7. Synchronise directement vers le dépôt interface les deux fichiers publics :
   - `data/player-availability/chatgpt-latest.json`
   - `data/player-availability/pending.json`
8. Archive `pending.json` dans l'artifact GitHub Actions `player-availability-pending` (conservation 14 jours).

Ce workflow ne déclenche pas la publication centrale du site : il synchronise directement les fichiers ci-dessus vers le dépôt interface.

## Cycle de recherche ChatGPT

1. Récupérer `data/processed/player-availability/pending.json` dans le dépôt moteur privé ou télécharger l'artifact `player-availability-pending` du workflow.
2. Joindre le JSON à ChatGPT et demander une recherche match par match, équipe par équipe.
3. ChatGPT complète les champs `checked_at_utc`, `research_status`, `coverage`, `facts` et `sources`. Il ne doit pas modifier les identifiants, équipes, compétition, saison ni coup d'envoi.
4. Vérifier que le JSON retourné est valide et complet, puis le déposer dans `data/player-availability/completed.json` du dépôt public `SamSEILLER/PronoFoot-AI-interface` et valider le commit.
5. Le workflow horaire ou son lancement manuel récupère ce fichier, l'importe et synchronise les données traitées et les prochains matchs à compléter.

Le fichier `completed.json` est l'entrée des recherches ChatGPT. Les fichiers `chatgpt-history.json` et `chatgpt-latest.json` sont les données historisées et consolidées côté moteur. Le fichier `pending.json` est la liste des matchs à rechercher ou compléter.

## Schéma des observations

- `research_status` : `completed`, `partial` ou `not_researched`.
- `coverage.home/away` : `checked_no_issue`, `issues_found`, `partial`, `not_checked`.
- `facts[]` : joueur, côté, catégorie, statut, confiance, détails et URL source.
- Catégories : blessure, suspension, décision de l'entraîneur, doute, retour, autre.
- Statut : disponible, indisponible, incertain, inconnu.
- Confiance : confirmé, probable, incertain.

`checked_no_issue` signifie uniquement qu'une recherche a été faite et qu'aucun problème n'a été trouvé dans les sources consultées. Ce n'est pas une garantie d'absence d'indisponibilité.

## Historisation et sécurité

L'import :

- valide l'ensemble du fichier avant toute écriture ;
- refuse les faits sans URL HTTP(S), les identifiants dupliqués et les valeurs hors schéma ;
- est idempotent grâce à une empreinte de chaque observation ;
- ajoute les observations à `chatgpt-history.json` sans supprimer les anciennes ;
- met à jour `chatgpt-latest.json` avec la dernière vérification, tout en conservant les derniers faits sourcés par joueur ; une observation vide ou `not_checked` ne les efface pas ;
- remplace un ancien signalement uniquement lorsqu'un fait plus récent documente explicitement une nouvelle situation pour le même joueur ;
- transmet jusqu'à cinq observations précédentes à ChatGPT afin de préserver le contexte et les sources.

Les informations PitchAPI ne sont jamais modifiées par cet import.

## Prompt à utiliser avec le fichier exporté

> Analyse tous les matchs du JSON joint, un par un, pour les deux équipes. Recherche les informations actuelles sur les blessures, suspensions, joueurs incertains, décisions/exclusions de l'entraîneur et retours de blessure. Privilégie les sources officielles des clubs, conférences de presse et médias sportifs fiables. Pour chaque fait, fournis le nom du joueur, le côté (home/away), la catégorie, le statut, le niveau de confiance, un résumé court, l'URL de la source, son titre et sa date de publication si disponible. Renseigne la date de vérification UTC et la couverture de chaque équipe. Ne modifie jamais les identifiants, équipes, compétition, saison ou coup d'envoi. N'invente aucune information. Si tu ne trouves rien, indique partial ou not_checked ; utilise checked_no_issue uniquement si tu as réellement vérifié les informations disponibles. Conserve les observations précédentes comme contexte et ne les présente pas comme des informations nouvelles sans revalidation. Retourne uniquement le JSON complet, valide, sans commentaire ni bloc Markdown.
