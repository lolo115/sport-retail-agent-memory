# Prérequis techniques : modèles et environnement (Coach Sport, Free Edition)

Ce document liste ce dont l'application a besoin pour fonctionner : les modèles d'IA et les critères qu'ils doivent
remplir, puis l'environnement. Les guides d'installation sont [README.fr.md](../README.fr.md) et
[README.en.md](../README.en.md).

## 1. Les trois modèles utilisés

| Rôle | Endpoint Model Serving | Ce que le modèle doit savoir faire |
|---|---|---|
| Agent (conversation) | `databricks-qwen35-122b-a10b` | appeler des outils (« function calling »), y compris plusieurs à la fois ; respecter la consigne de ne citer que des produits renvoyés par le catalogue ; répondre en français et en anglais |
| Distillation (résumé d'une session en faits) | `databricks-qwen3-next-80b-a3b-instruct` | renvoyer un objet JSON propre, rapidement ; aucun outil n'est nécessaire |
| Embeddings (mémoire et catalogue) | `databricks-qwen3-embedding-0-6b` | produire des vecteurs de **1 024 dimensions**, multilingues (français et anglais) |

Les trois endpoints sont appelés par la route compatible OpenAI de Model Serving (`/serving-endpoints/chat/completions`
pour les deux premiers, `/serving-endpoints/<nom>/invocations` pour les embeddings). L'application doit avoir le droit
**CAN_QUERY** sur chacun : `./deploy.sh setup` les déclare comme ressources de l'App lors de sa création.

## 2. Résultats des tests (Free Edition, 22/12/2026)

Critère pour l'agent, sur le premier message d'Inès (deux essais par modèle) : appeler `remember` et `search_products`,
sans inventer de produit (tout SKU cité doit exister dans le catalogue).

| Modèle | Résultat |
|---|---|
| `databricks-qwen35-122b-a10b` | réussi 2 fois sur 2, 5 à 7 s : **retenu pour l'agent** |
| `databricks-gpt-oss-120b` | réussi, mais 70 à 130 s par message : trop lent pour une démonstration |
| `databricks-qwen3-next-80b-a3b-instruct` | saute des appels d'outils et invente des produits : écarté pour l'agent, **retenu pour la distillation** (environ 1 s, résultat stable sur 3 essais) |
| `databricks-llama-4-maverick`, `databricks-meta-llama-3-3-70b-instruct` | endpoints dépréciés sur Free Edition |

Point d'attention : Qwen3.5 est un modèle « à raisonnement ». Il réfléchit avant de répondre (blocs `reasoning` puis
`text`), et ce raisonnement ne peut pas être désactivé sur cet endpoint (`reasoning_effort` est accepté mais sans
effet). D'où deux réglages :

- un budget de 4 000 jetons de sortie pour l'agent (`max_tokens` dans `app/agent.py`) ;
- un modèle sans raisonnement pour la distillation : avec Qwen3.5, le raisonnement consommait tout le budget et aucun
  JSON n'était renvoyé.

Durée observée d'un message : environ 7 à 18 secondes, davantage pour le premier message après une mise en veille.

## 3. Changer de modèle

Les modèles se règlent dans `app/app.yaml`, sans toucher au code :

| Variable | Rôle |
|---|---|
| `LLM_API` | `serving` (endpoint Model Serving, Free Edition) ou `gateway` (model service de Unity AI Gateway, workspace standard) |
| `LLM_MODEL`, `LLM_LABEL` | modèle de l'agent et libellé affiché dans l'interface |
| `DISTILL_MODEL` | modèle de la distillation |
| `EMBED_ENDPOINT` | modèle d'embeddings |

Ensuite :

1. Donnez à l'App le droit d'appeler le nouvel endpoint : dans le workspace, ouvrez **Compute → Apps → l'App →
   Edit → App resources** et ajoutez l'endpoint avec la permission *Can query*. Pour une nouvelle installation, il suffit
   de modifier les variables `LLM`, `DISTILL` et `EMBED` en tête de `deploy.sh` avant `./deploy.sh setup`.
2. Redéployez : `./deploy.sh deploy`.

Un nouveau modèle d'agent doit remplir les critères de la partie 2. `./deploy.sh test` les vérifie : mémorisation,
rappel dans une nouvelle session, oubli, effacement.

Changer de modèle d'**embeddings** est plus lourd :

- la dimension 1 024 est fixée dans le schéma (`vector(1024)` dans `sql/01_schema.sql`) et dans l'index du store
  (`EMBED_DIMS` dans `app/config.py`, `dims` dans `scripts/setup_langgraph.py`) ;
- les embeddings du catalogue sont pré-calculés avec qwen3 (`data/products_emb.jsonl`) ;
- il faut donc recalculer ces fichiers et recréer les tables concernées.

## 4. Environnement

| Élément | Prérequis |
|---|---|
| Workspace | Databricks Free Edition (ou workspace standard avec `LLM_API=gateway`) |
| Lakebase | un projet Postgres 17 (Free Edition : un seul par compte), extensions `vector` (pgvector) et `unaccent`, disponibles par défaut |
| Databricks App | une App (Free Edition : 3 par compte, arrêt automatique 24 h après chaque démarrage ou redéploiement) |
| Poste d'installation | CLI Databricks récente (commandes `databricks postgres`), Python 3.10 ou plus récent ; bash (macOS, Linux, WSL ou Git Bash sous Windows) |
| Quota | Free Edition applique un quota quotidien : au-delà, le calcul et les modèles sont coupés jusqu'au lendemain |
