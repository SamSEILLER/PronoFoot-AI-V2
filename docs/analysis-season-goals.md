# Statistiques de buts — audit et raccordement

> Dernière vérification des fichiers publiés : 12 novembre 2026. Ce document conserve les contrôles utiles de l'étape 1 et l'état réel du raccordement à l'interface.

## Fonction

Le moteur lit les matchs normalisés de `data/processed/matches/{slug}.json`, sélectionne la dernière saison disponible de chaque compétition et produit `data/processed/season-goals.json` via `src/pronofoot/season_stats.py`.

Le JSON décrit les résultats historiques par équipe. Les fréquences Over/Under portent sur le **total de buts du match** dans les rencontres disputées par l'équipe. Elles ne sont ni des buts marqués par l'équipe seule, ni des probabilités prédictives.

## Contrat utile du JSON

Métadonnées : `schema_version`, `provider`, `generated_at_utc`, `scope`, `markets`, `competitions`, `quality`.

Par compétition : identifiant, nom, pays, saison, nombre de matchs et équipes.

Par équipe : `team_id`, `team_name`, `played`, buts pour/contre, moyennes, splits domicile/extérieur et compteurs des marchés. Chaque marché expose un compte, un dénominateur et un pourcentage.

## Audit indépendant du 10 novembre

Le calcul a été réimplémenté indépendamment du générateur et comparé au JSON sur les douze compétitions :

- 12/12 compétitions contrôlées.
- 1 780 matchs et 272 équipes.
- Aucun écart détecté sur les saisons, équipes, buts, compteurs, moyennes et pourcentages comparés.
- Aucun identifiant de match manquant détecté dans les sources contrôlées.

Ce contrôle confirme la cohérence entre les fichiers historiques présents dans le dépôt et l'agrégat. Il ne vérifie pas chaque score directement auprès de PitchAPI et ne prouve pas l'exhaustivité de la saison. Les formats de saison observés étaient `2026/2027` et `2026` ; les autres formats restent à tester.

## Publication et interface — vérification du 12 novembre

- Le JSON moteur et le JSON d'interface ont le même blob SHA : `634148120fd7612856ec907af3be64c3ffb2acff`.
- Génération publiée : `2026-11-12T04:56:55.432278Z`.
- 12 compétitions et 272 équipes dans le fichier publié.
- `index.html` charge `scripts/display/matches.js`.
- Le module charge `./data/season-goals.json`, indexe les équipes par identifiant stable et filtre par compétition et saison du match.
- Les états d'absence et les erreurs de chargement sont traités sans substituer une autre compétition/saison.
- Les statistiques sont présentées dans l'accordéon « Analyse & IA » et identifiées comme descriptives.

### Données de matchs futurs disponibles

Le fichier publié `data/matches_future.json` contient 109 rencontres datées du 20 au 25 novembre 2026. Contrôle des identifiants : les deux équipes de chacune des 109 rencontres sont présentes dans les statistiques de leur compétition.

Le test de bout en bout sur ces rencontres est désormais possible. Il reste à le réaliser dans un navigateur, sur ordinateur et mobile. La vérification statique du code ne certifie pas le rendu visuel ni le comportement réel du site déployé.

## Limites et prochaines vérifications

1. Afficher ou vérifier la fraîcheur de `generated_at_utc` dans l'interface.
2. Tester la sélection d'un vrai match futur et le contenu de chaque accordéon.
3. Tester le rendu desktop/mobile et la console réseau.
4. Vérifier les formats de saison atypiques et les saisons interrompues.
5. Conserver des seuils d'échantillon explicites avant toute comparaison ou prédiction.

Les fréquences historiques ne doivent jamais être présentées comme des probabilités de pari. Le modèle de buts attendus est documenté séparément dans le plan de l'onglet Analyse.

## Fichiers de référence

- `src/pronofoot/season_stats.py`
- `tests/test_season_stats.py`
- `data/processed/season-goals.json`
- `SamSEILLER/PronoFoot-AI-interface/data/season-goals.json`
- `SamSEILLER/PronoFoot-AI-interface/scripts/display/matches.js`
- [Plan global de l'onglet Analyse](analyse-plan.md)
