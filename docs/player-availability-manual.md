# Disponibilité des joueurs — workflow manuel ChatGPT

## Principe

Le workflow conserve deux sources indépendantes :
- **PitchAPI** : données et instantanés collectés automatiquement par le module compositions existant.
- **ChatGPT** : recherches documentées, déclenchées manuellement par l'envoi du fichier exporté.

Une absence n'est jamais déduite d'une information manquante. Chaque fait ChatGPT doit contenir une URL source, un niveau de confiance et une date de vérification.

## Cycle quotidien

1. L'exporteur quotidien produit `data/processed/player-availability/pending.json` avec les matchs dont le coup d'envoi se situe dans les 7 prochains jours.
2. Télécharger ce fichier depuis le dépôt GitHub et le joindre à une conversation ChatGPT.
3. Demander une recherche match par match, équipe par équipe, en privilégiant les communiqués des clubs, conférences de presse et médias fiables.
4. ChatGPT complète les champs `checked_at_utc`, `research_status`, `coverage`, `facts` et `sources`. Il ne modifie jamais les identifiants, équipes, compétition ou coup d'envoi.
5. Enregistrer le résultat sous `data/processed/player-availability/completed.json`.
6. Lancer `python -m pronofoot.player_availability import` (ou le workflow d'import manuel une fois ajouté).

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
- met à jour `chatgpt-latest.json` en retenant, pour chaque match, la vérification la plus récente.

Les informations PitchAPI ne sont jamais modifiées par cet import. Les données ChatGPT ne remplacent pas les compositions officielles.

## Utilisation depuis GitHub

- Le workflow `Disponibilités joueurs — export et import ChatGPT` s'exécute chaque jour à 06:15 UTC et met à jour `pending.json`.
- Il peut aussi être lancé manuellement dans l'onglet **Actions** du dépôt.
- Télécharger `data/processed/player-availability/pending.json` depuis le dépôt privé ou récupérer l'artefact `player-availability-pending` du workflow.
- Joindre le JSON dans ChatGPT avec le prompt ci-dessous.
- Enregistrer le résultat complet dans le dépôt, au chemin exact `data/processed/player-availability/completed.json` (ajout ou remplacement du fichier via GitHub).
- Le push de ce fichier déclenche automatiquement l'import. Le workflow valide le JSON, ajoute l'historique et publie la dernière version sur le site public.

### Prompt à utiliser avec le fichier exporté

> Analyse tous les matchs du JSON joint, un par un, pour les deux équipes. Recherche les informations actuelles sur les blessures, suspensions, joueurs incertains, décisions/exclusions de l'entraîneur et retours de blessure. Privilégie les sources officielles des clubs, conférences de presse et médias sportifs fiables. Pour chaque fait, fournis le nom du joueur, le côté (home/away), la catégorie, le statut, le niveau de confiance, un résumé court, l'URL de la source, son titre et sa date de publication si disponible. Renseigne la date de vérification UTC et la couverture de chaque équipe. Ne modifie jamais les identifiants, équipes, compétition, saison ou coup d'envoi. N'invente aucune information. Si tu ne trouves rien, indique partial ou not_checked ; utilise checked_no_issue uniquement si tu as réellement vérifié les informations disponibles. Conserve les observations précédentes comme contexte et ne les présente pas comme des informations nouvelles sans revalidation. Retourne uniquement le JSON complet, valide, sans commentaire ni bloc Markdown.

