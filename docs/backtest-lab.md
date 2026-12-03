# Phase 1 — Laboratoire de backtest

**Statut : audit automatisé corrigé et normalisation/évaluation initiale implémentées ; validation réelle par le prochain workflow requise.**

## 1. But

Disposer d'un outil reproductible, indépendant des moteurs, qui répond à une question simple : « Sur des matchs dont le résultat n'était pas connu au moment du pronostic, quel moteur prédit le mieux chaque marché, avec quelle couverture et quelle incertitude ? »

Le laboratoire ne doit ni modifier les moteurs ni recalculer les anciens pronostics. Il lit les archives immuables, évalue les prédictions enregistrées et produit des rapports comparables.

## 2. Audit initial des sources existantes

Audit réalisé à partir des fichiers du dépôt privé consultés le 3 décembre 2026. Il s'agit d'un audit de structure et de logique ; les volumes réels, la complétude des archives et les performances n'ont pas encore été recalculés depuis les fichiers locaux du workflow.

| Source | Nature | Éléments disponibles | Limites à traiter |
|---|---|---|---|
| `data/processed/prediction-history.json` | V1 | Snapshots de fréquences historiques, marchés +1,5, +2,5 et BTTS, scores finaux ajoutés après le match | Fréquences descriptives, pas des probabilités ; seuil historique V1 de 70 % ; snapshots créés à J-1 |
| `data/processed/prediction-history-v2-poisson.json` | V2 | Probabilités Poisson, lambdas domicile/extérieur, prédictions et évaluations | Archive J-1 ; statut de calibration déclaré `not_calibrated` ; BTTS a pu être reconstitué à partir des lambdas pour d'anciens enregistrements |
| `data/processed/prediction-history-v3-poisson.json` | V3 | Probabilités Poisson après ajustements contextuels, diagnostics et décomposition des ajustements | Archive mêlant un bootstrap historique V2 explicitement identifié et des snapshots V3 contextualisés ; calibration non démontrée |
| `data/processed/prediction-engine-results.json` | Flux commun | Normalisation des snapshots historiques et données futures V1/V2/V3 pour l'interface | Vue de publication, pas une archive statistique indépendante ; ne doit pas devenir la source de vérité si elle perd des détails d'archive |
| `data/processed/prediction-engine-v1-1.json` | V1.1 | Variante indépendante basée sur les fréquences V1, seuils par marché 85 % / 75 % / 65 % | Même information prédictive sous-jacente que V1 ; variante de sélection, pas modèle probabiliste indépendant |

### Points de vigilance confirmés

1. **Comparabilité temporelle :** les archives V1 et V2 créent leurs snapshots à J-1. V3 utilise aussi des snapshots J-1 et conserve une provenance explicite pour les entrées importées lors du bootstrap depuis V2.
2. **V1 et V1.1 ne produisent pas de probabilités calibrées.** Leur taux de réussite et leur couverture peuvent être comparés, mais Brier Score et Log Loss ne doivent pas être calculés à partir des seuls verdicts/fréquences comme s'il s'agissait de probabilités de match.
3. **V1.1 n'est pas indépendant statistiquement de V1.** Il reprend ses fréquences et change les seuils de décision ; les deux résultats ne doivent pas être présentés comme deux modèles indépendants dans un ensemble.
4. **V2 et V3 déclarent `not_calibrated`.** Le laboratoire doit mesurer leur calibration, sans présumer qu'elle est bonne.
5. **Bootstrap V3 :** les enregistrements importés de V2 doivent rester identifiés et être séparés des véritables snapshots V3 contextualisés dans les rapports V3.
6. **Évaluations incomplètes :** un match sans score final valide, ou avec statut non terminé/incertain, doit rester exclu des métriques et apparaître dans les compteurs d'exclusion.
7. **Données communes :** la comparaison directe doit se faire sur le même ensemble de matchs évaluables pour les moteurs comparés, en plus des résultats sur l'ensemble propre à chaque moteur.

## 3. Périmètre fonctionnel du laboratoire

### 3.1 Moteurs et marchés

Moteurs suivis :
- V1 — fréquences historiques ;
- V1.1 — seuils différenciés appliqués aux fréquences V1 ;
- V2 — Poisson indépendant ;
- V3 — Poisson avec ajustements contextuels.

Marchés suivis :
- Over 1,5 buts ;
- Over 2,5 buts ;
- BTTS.

### 3.2 Métriques

**Pour tous les moteurs, par marché :**
- matchs évalués et matchs exclus ;
- couverture : part des matchs disposant d'une prédiction exploitable ;
- taux de réussite / accuracy ;
- matrice de confusion : vrais positifs, faux positifs, vrais négatifs, faux négatifs ;
- précision, rappel et spécificité, lorsque les effectifs le permettent ;
- résultats par compétition, saison, mois et période glissante.

**Pour V2 et V3 uniquement lorsque la probabilité pré-match est réellement présente :**
- Brier Score ;
- Log Loss avec protection numérique documentée ;
- courbe de calibration par classes de probabilité ;
- écart entre probabilité moyenne annoncée et fréquence réellement observée.

**Pour V1/V1.1 :**
- taux de réussite conditionnel au seuil ;
- nombre de sélections et couverture ;
- balayage des seuils avec échantillon affiché ;
- aucune métrique probabiliste tant qu'une probabilité explicite et justifiée n'est pas disponible.

### 3.3 Incertitude statistique

Chaque taux doit être présenté avec son effectif et un intervalle de confiance (Wilson à 95 % recommandé pour les proportions). Un taux de 100 % sur quelques matchs ne doit jamais être interprété comme une garantie ni comme une preuve de supériorité.

Les comparaisons entre moteurs doivent signaler les différences d'effectifs et privilégier les matchs communs. Les résultats par sous-groupe sont masqués ou marqués « échantillon insuffisant » lorsque le volume est trop faible.

## 4. Protocole anti-fuite temporelle

1. Utiliser uniquement le snapshot enregistré avant le coup d'envoi.
2. Vérifier `snapshot_at_utc < kickoff_utc`. Tout snapshot postérieur ou sans horodatage vérifiable est exclu du backtest principal et comptabilisé séparément.
3. Vérifier la provenance du snapshot et le statut du match.
4. N'utiliser les scores finaux que comme vérité terrain après confirmation d'un statut terminé et de deux scores valides.
5. Ne jamais recalculer une ancienne prédiction à partir des statistiques, compositions, absences ou données météo actuellement disponibles.
6. Séparer chronologiquement réglage et test : les seuils/paramètres sont déterminés sur une période passée, puis évalués sur une période ultérieure jamais utilisée pour les choisir.
7. Dédupliquer les matchs par identifiant fournisseur stable ; documenter les collisions et les identifiants manquants.

## 5. Architecture technique proposée

Le module `src/pronofoot/backtest_lab.py` audite les quatre archives en lecture seule, normalise les snapshots et produit les évaluations binaires par match et marché. Les sorties sont `archive-quality-audit.json`, `backtest-report.json`, `backtest-matches.json` et `backtest-predictions-by-market.json` dans `data/processed/backtest/`. Le workflow conserve désormais aussi l'archive V1.1 générée dans le dépôt privé pour rendre le backtest reproductible. Le module doit :
- lit les archives V1, V2 et V3, ainsi que l'archive V1.1 publiée ou recopiée dans le dépôt privé par un flux contrôlé ;
- normalise les snapshots dans un schéma commun sans écraser les champs propres à chaque moteur ;
- construit les évaluations par match et marché ;
- calcule les métriques déterministes et probabilistes adaptées ;
- produit un JSON de rapport versionné dans `data/processed/backtest/` ;
- peut être exécuté localement et dans GitHub Actions sans dépendre de l'interface web.

Sorties générées :
- `data/processed/backtest/backtest-report.json` : agrégats, métriques, provenance, effectifs et exclusions ;
- `data/processed/backtest/archive-quality-audit.json` : qualité structurelle et temporelle des archives ;
- `data/processed/backtest/backtest-matches.json` : table normalisée par match et moteur, utile pour audit ;
- `data/processed/backtest/backtest-predictions-by-market.json` : table normalisée par match, moteur et marché ;
- un rapport Markdown lisible, généré à partir du JSON.

Le laboratoire doit être en lecture seule vis-à-vis des archives sources.

## 6. Découpage d'implémentation

### Étape 1 — Audit automatisé des archives
- [x] créer le module d'audit en lecture seule ;
- [x] ajouter des tests unitaires initiaux ;
- [x] intégrer son exécution au workflow ;
- [x] exécuter le workflow initial et examiner le rapport structurel ;
- [x] distinguer les snapshots historiques V1.1 des fixtures futures sans snapshot ;
- [ ] exécuter le workflow avec la normalisation/évaluation corrigées et contrôler les rapports ;
- recenser le nombre de snapshots par moteur, leur période et leurs statuts ;
- mesurer les champs manquants, doublons, scores invalides et horodatages incohérents ;
- distinguer V3 bootstrap V2 et V3 contextualisé ;
- vérifier l'alignement des identifiants et marchés ;
- publier un rapport de qualité avant de calculer les performances.

### Étape 2 — Normalisation et évaluations
- [x] créer le schéma interne commun ;
- [x] produire une ligne par match et moteur et une ligne par match, moteur et marché ;
- [x] définir les exclusions et motifs d'exclusion ;
- [x] calculer les premières métriques de classification et les métriques probabilistes V2/V3 ;
- [x] construire la liste des identifiants éligibles communs aux quatre moteurs ;
- [ ] contrôler les effectifs réels et les métriques après exécution du workflow.

### Étape 3 — Métriques et intervalles
- implémenter les métriques binaires ;
- ajouter Brier / Log Loss / calibration uniquement pour les probabilités disponibles ;
- ajouter intervalles de Wilson et garde-fous sur les petits échantillons.

### Étape 4 — Backtest chronologique
- définir une période d'entraînement et une période de test strictement ordonnées ;
- tester les seuils V1.1 sans les optimiser sur la période de test ;
- comparer les moteurs sur les mêmes matchs ;
- produire une synthèse par compétition et par période.

### Étape 5 — Tests, automatisation et rapport
- tests unitaires avec jeux synthétiques connus ;
- tests anti-fuite temporelle, déduplication et données manquantes ;
- intégration contrôlée au workflow GitHub Actions ;
- rapport reproductible avec date de génération, version de schéma et empreinte des sources.

## 7. Critères d'acceptation

Le laboratoire sera considéré comme opérationnel lorsque :
- aucune archive source n'est modifiée par son exécution ;
- chaque prédiction évaluée est traçable jusqu'à son snapshot d'origine ;
- les snapshots postérieurs au coup d'envoi sont exclus du backtest principal ;
- les matchs incomplets sont comptabilisés avec un motif d'exclusion ;
- V1/V1.1 ne reçoivent pas de score probabiliste artificiel ;
- les métriques probabilistes sont calculées uniquement sur les probabilités pré-match disponibles ;
- les résultats affichent systématiquement effectifs, couverture et incertitude ;
- les comparaisons communes utilisent exactement les mêmes matchs ;
- le rapport est reproductible et couvert par des tests automatisés.

## 8. Hors périmètre de la Phase 1

- modifier les seuils V1.1 ;
- modifier les pondérations ou barèmes V3 ;
- réentraîner ou recalibrer V2/V3 ;
- créer V4 ou Dixon-Coles ;
- publier des recommandations de paris ou de value sans cotes vérifiées.

**Décision de méthode :** tant que le laboratoire n'a pas établi une base de comparaison fiable, aucun moteur existant ne doit être déclaré supérieur sur la seule base d'un taux de réussite brut.


## 9. Précisions sur V1.1 et les métriques normalisées

L'archive V1.1 est un flux de publication qui contient des matchs historiques et des matchs futurs. Les enregistrements futurs ont normalement `historical=false`, `snapshot_at_utc=null`, `actual=null` et un statut `pending`. Ils ne doivent pas être considérés comme 194 snapshots historiques corrompus : ils sont comptabilisés séparément comme enregistrements futurs/non historiques et exclus du backtest.

Pour chaque ligne historique, l'éligibilité exige :
- un identifiant de match ;
- un coup d'envoi et un snapshot horodatés avec fuseau ;
- `snapshot_at_utc < kickoff_utc` ;
- deux scores finaux entiers et non négatifs ;
- un statut d'évaluation terminé.

Les verdicts V1/V1.1 restent catégoriels. Aucune probabilité n'est fabriquée à partir des fréquences ou des seuils. Pour V2/V3, Brier Score et Log Loss utilisent uniquement `probability_yes`, jamais `prediction_probability` qui peut représenter la probabilité du côté sélectionné et non celle du OUI. Les enregistrements V3 restent ventilés par `source_type`.
