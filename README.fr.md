# Coach Sport : un agent IA qui se souvient, construit sur Lakebase (Databricks Free Edition)

*[English version: README.en.md](README.en.md)*

Coach Sport est une petite application de démonstration : un assistant conversationnel pour une **enseigne de sport
fictive**. Il conseille les clients, cherche dans un catalogue de produits, vérifie les stocks des magasins et, surtout,
**se souvient de chaque client d'une conversation à l'autre** (pointure, sport pratiqué, budget, objectifs...).

Toute cette mémoire est rangée dans des tables de base de données ordinaires, dans **Lakebase**, la base Postgres
intégrée à Databricks. L'application tourne sur la version gratuite de Databricks (**Free Edition**), sans carte bancaire.

Toutes les données sont fictives : 577 produits générés, 8 magasins inventés, 3 clients inventés.

---

## 1. Les notions essentielles en deux minutes

| Terme | Ce que ça veut dire ici |
|---|---|
| **Workspace Databricks** | Votre espace Databricks, accessible par une adresse du type `https://dbc-xxxx.cloud.databricks.com`. Tout ce qui suit y vit. |
| **Free Edition** | La version gratuite et personnelle de Databricks. Elle a des limites d'usage quotidiennes (voir la partie 4). |
| **Lakebase** | Une base de données **PostgreSQL** gérée par Databricks. Il n'y a pas de serveur à installer, elle s'adapte toute seule à la charge et se met en veille quand elle ne sert pas. Elle s'organise en **projet**, qui contient des **branches** (des copies indépendantes des données) ; chaque branche tourne sur un **compute**, le serveur Postgres qui exécute les requêtes. |
| **Databricks App** | Une application web hébergée par Databricks. Elle tourne sous sa propre identité, un **service principal**, qui ne reçoit que les droits dont elle a besoin. |
| **Model Serving** | Le service Databricks qui expose des modèles d'IA par API. L'application en utilise trois : un pour converser, un pour résumer, un pour calculer des embeddings. |
| **LangGraph** | Une bibliothèque Python open source pour construire des agents d'IA. Elle fournit des classes prêtes à l'emploi pour stocker la mémoire d'un agent dans Postgres. |
| **Mémoire court terme** | La conversation en cours : messages, appels d'outils, résultats. LangGraph l'enregistre sous forme de **checkpoints**, un par étape. |
| **Mémoire long terme** | Ce que l'agent retient d'un client d'une session à l'autre, rangé en petites fiches : profil, préférences, projets, achats. |
| **Embedding** | Une liste de 1 024 nombres qui résume le sens d'un texte. Deux textes de sens proche ont des embeddings proches : c'est ainsi que l'agent retrouve « pointure 38 » quand le client parle de « chaussures ». L'extension **pgvector** stocke et recherche ces vecteurs dans Postgres. |
| **Distillation** | Après une conversation, un modèle d'IA la relit et n'en garde que les faits durables, fusionnés dans les fiches du client. |

---

## 2. Comment l'application est construite

```
   Navigateur (client / présentateur)
          │
          ▼
 ┌─────────────────────────── Databricks App « sport-retail-agent-memory » ─────────────────────────────┐
 │  Interface web (HTML + JavaScript)  ──►  API FastAPI (Python)  ──►  Agent LangGraph « Coach Sport »    │
 └───────────────────────────────┬────────────────────────────────────────────────┬─────────────────────┘
                                 │ SQL (Postgres)                                 │ HTTPS
                                 ▼                                                ▼
 ┌──────────── Projet Lakebase « sport-retail-agent-memory », base agent_memory ──────┐   ┌──── Model Serving ────┐
 │ schéma langgraph  : checkpoints (mémoire court terme), store + vecteurs (long terme)│   │ agent : Qwen3.5 122B  │
 │ schéma catalogue  : produits, magasins, stocks (données métier)                     │   │ résumé : Qwen3-Next   │
 │ schéma coach      : journal de chaque tour, distillations, audit RGPD               │   │ embeddings : qwen3    │
 └─────────────────────────────────────────────────────────────────────────────────────┘   └───────────────────────┘
```

**Ce qui se passe quand un client envoie un message**

1. **Rappel.** L'application calcule l'embedding du message et cherche, dans la mémoire long terme du client, les fiches
   les plus proches (une requête pgvector). Les faits trouvés sont ajoutés aux consignes de l'agent.
2. **Agent.** Le modèle d'IA lit la conversation (LangGraph la recharge depuis les checkpoints) et décide quels outils
   appeler :
   - `search_products` : chercher dans le catalogue, par le sens et par les mots, en une seule requête SQL ;
   - `check_stock` : stock d'un produit dans un magasin ;
   - `remember`, `recall_memory`, `forget`, `list_all_memories` : lire et écrire la mémoire du client.
3. **Enregistrement.** LangGraph écrit le nouvel état de la conversation (checkpoints). Les faits mémorisés avec
   `remember` vont dans la table `store`, et leur embedding dans `store_vectors`.
4. **Trace.** L'application journalise chaque requête SQL, appel au modèle et appel d'outil. L'**inspecteur** de
   l'interface les affiche : on voit exactement ce que l'agent lit et écrit.

Le bouton **« Distiller la session »** lance la distillation : un modèle relit toute la conversation et fusionne ses
faits durables dans les fiches du client.

**Pourquoi une seule base Postgres pour tout ?** La mémoire, le catalogue et les stocks sont au même endroit. L'agent
peut croiser « ce client est à Lyon » (mémoire) et « stock du magasin de Lyon » (catalogue) sans service
supplémentaire, et l'on peut tout interroger, analyser, sauvegarder ou effacer en SQL.

**Ce que contient l'interface**

| Onglet | Contenu |
|---|---|
| Parcours démo | 8 étapes guidées, chacune avec une explication et un bouton « Lancer » |
| Agent | la conversation, la mémoire du client et l'inspecteur (SQL, modèle, outils) |
| Explorateur de données | des requêtes SQL prêtes à l'emploi sur les tables (mémoire, vecteurs, recherche sémantique, volumétrie), plus un SQL libre en lecture seule |
| Architecture | schéma, briques de la mémoire, latence mesurée dans la démo, limites Free Edition |
| Sécurité & RGPD | modèle de sécurité et effacement complet d'un client (droit à l'oubli) |

**Carte du code**

| Fichier | Rôle |
|---|---|
| `app/agent.py` | l'agent et les étapes d'un tour (rappel, agent, journal) |
| `app/memory_selfmanaged.py` | **la mémoire** : checkpoints, store, outils mémoire, distillation, effacement RGPD |
| `app/catalogue_tools.py` | outils métier (recherche produits, stocks) |
| `app/main.py` | API appelée par l'interface |
| `app/platform_clients.py` | connexion à Lakebase avec jeton OAuth renouvelé, traçage SQL |
| `app/static/` | interface web (sans étape de build) |
| `sql/` | schéma de la base et droits de l'application |
| `scripts/` | installation, données de démo, test de bout en bout |
| `deploy.sh` | commandes d'installation et de déploiement |

Le code est commenté en français.

---

## 3. Déployer sur Free Edition, pas à pas

Comptez environ **15 minutes**, surtout de l'attente. Les commandes fonctionnent telles quelles sur macOS et Linux. Sous
Windows, utilisez **WSL** ou **Git Bash** : le script est écrit en bash.

### Étape 1 : créer un compte Free Edition

Inscrivez-vous sur la [page Free Edition](https://docs.databricks.com/aws/en/getting-started/free-edition) avec une
adresse e-mail personnelle. Une fois connecté, copiez l'adresse de votre workspace depuis la barre d'adresse du
navigateur, par exemple `https://dbc-1234abcd-5678.cloud.databricks.com`.

> Free Edition est gratuite, sans limite de durée et sans paiement. Si un message vous demande « d'ajouter un moyen de
> paiement », le compte est très probablement un **essai gratuit** (crédits valables 28 jours), pas Free Edition.

### Étape 2 : installer les outils

- **CLI Databricks** (l'outil en ligne de commande). Voir le
  [guide d'installation](https://docs.databricks.com/aws/en/dev-tools/cli/install) :
  - macOS : `brew tap databricks/tap && brew install databricks`
  - Linux / macOS : `curl -fsSL https://raw.githubusercontent.com/databricks/setup-cli/main/install.sh | sh`
  - Windows : `winget install Databricks.DatabricksCLI`
- **Python 3.10 ou plus récent** (`python3 --version` pour vérifier).

### Étape 3 : connecter la CLI à votre workspace

```bash
databricks auth login --host https://dbc-1234abcd-5678.cloud.databricks.com --profile freetier
```

Une fenêtre de navigateur s'ouvre : connectez-vous avec votre compte Free Edition. La CLI enregistre alors un profil de
connexion nommé `freetier`, que tous les scripts utilisent.

### Étape 4 : préparer le paquet

Décompressez le paquet, ouvrez un terminal dans son dossier, puis installez les dépendances Python des scripts
d'installation :

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.in
./deploy.sh check        # vérifie la CLI, la connexion et Python
```

### Étape 5 : installer et déployer

```bash
./deploy.sh all
```

Cette seule commande :

1. **crée le projet Lakebase** `sport-retail-agent-memory` (Postgres 17) ;
2. **prépare la base** : la base `agent_memory`, ses trois schémas, le catalogue fictif avec des embeddings déjà
   calculés, et les tables LangGraph ;
3. **crée la Databricks App** et déclare les trois modèles qu'elle a le droit d'appeler ;
4. **donne à l'identité de l'application** (service principal) uniquement ce dont elle a besoin : utiliser le projet,
   lire et écrire la mémoire, lire le catalogue ;
5. **déploie le code**, puis **remplit un historique de démonstration** pour deux clients, Camille et la famille Le Goff.
   Inès reste vierge pour la démo en direct.

À la fin, le script affiche l'adresse de l'application. Vous pouvez le relancer sans risque : chaque étape vérifie ce
qui existe déjà.

### Étape 6 : ouvrir l'application

Ouvrez l'adresse (connectez-vous avec votre compte Databricks si on vous le demande) et commencez par l'onglet
**Parcours démo**. En option, `./deploy.sh test` lance un test de bout en bout (conversation, mémoire, distillation,
oubli, effacement) sur l'application déployée.

### Commandes du quotidien

| Commande | Usage |
|---|---|
| `./deploy.sh status` | adresse et état de l'application |
| `./deploy.sh start` / `stop` | démarrer ou arrêter l'application (sur Free Edition, elle s'arrête seule au bout de 24 h) |
| `./deploy.sh deploy` | redéployer après une modification du code |
| `./deploy.sh local` | lancer l'application sur votre poste (`http://127.0.0.1:8794`), reliée à la même base |

### Tout supprimer

```bash
databricks apps delete sport-retail-agent-memory -p freetier
databricks postgres delete-project projects/sport-retail-agent-memory -p freetier          # récupérable quelques jours
databricks postgres delete-project projects/sport-retail-agent-memory --purge -p freetier  # définitif, libère le nom
```

Un `delete-project` simple garde le projet récupérable quelques jours et réserve son nom ; `--purge` le supprime
définitivement (irréversible), et le nom peut être réutilisé tout de suite.

---

## 4. Les limites de Free Edition, et comment l'application s'y adapte

| Limite | Effet sur la démo |
|---|---|
| **Un seul projet Lakebase** par compte | mémoire, catalogue et journal partagent le même projet. Si vous avez déjà un projet, supprimez-le, ou indiquez son nom avec `LB_PROJECT=<nom>` et modifiez `LB_ENDPOINT` dans `app/app.yaml`. |
| Projet Lakebase : **512 Mo par branche**, compute de **1 CU** qui se met en veille (valeurs observées sur le projet) | la démo utilise quelques Mo. Le premier message après une mise en veille prend quelques secondes de plus. |
| **3 applications** par compte ; une application **s'arrête 24 h** après son démarrage ou son redéploiement | lancez `./deploy.sh start` avant une démo. |
| **Quota quotidien** | au-delà, le calcul est coupé jusqu'au lendemain (« you have hit your free daily limit »). Les embeddings du catalogue sont pré-calculés pour l'économiser. |
| **Choix de modèles limité** (pas tous les modèles de Databricks, ni les model services de Unity AI Gateway) | l'agent utilise **Qwen3.5 122B** : parmi les modèles testés, c'est celui qui appelle les outils de façon fiable, sans inventer de produits. La distillation utilise **Qwen3-Next 80B**, plus rapide pour résumer. Un tour prend environ 7 à 18 secondes. |
| La **mémoire d'agent managée** de Databricks (Beta) ne peut pas distiller sur Free Edition | cette version reste **100 % self-managed** : vous possédez et maîtrisez les tables de la mémoire. |

Source : [limites de Free Edition](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations).

---

## 5. En cas de problème

| Message ou symptôme | Cause et solution |
|---|---|
| `profil « freetier » non connecté` | refaites l'étape 3. |
| `CLI trop ancienne` | mettez à jour la CLI Databricks (étape 2). |
| `you've exhausted your available credits... add a payment method` | le compte est très probablement un **essai gratuit** sans crédits, pas Free Edition : créez un compte Free Edition. |
| `you have hit your free daily limit` | quota du jour atteint : réessayez le lendemain. |
| L'application affiche une erreur ou ne répond plus | elle s'est peut-être arrêtée au bout de 24 h : `./deploy.sh start`. Sinon, consultez ses journaux dans le workspace, sous **Compute → Apps → sport-retail-agent-memory → Logs**. |
| `A project ... already exists` ou erreur de quota sur Lakebase | Free Edition n'autorise qu'un projet : réutilisez-le (voir la partie 4) ou supprimez l'ancien. |
| `permission denied` dans l'application | relancez `./deploy.sh setup`, qui redonne ses droits à l'application. |

---

## 6. Pour aller plus loin

- **Branches Lakebase.** Créez en quelques secondes une copie de la base pour tester une nouvelle version de l'agent sur
  de vraies mémoires, sans toucher à la production.
- **Workspace standard.** La même application peut utiliser les modèles de Unity AI Gateway : renseignez `LLM_API=gateway`
  et `LLM_MODEL` dans `app/app.yaml`.
- **Analytique.** Les conversations et les mémoires sont des tables Postgres : elles peuvent alimenter le lakehouse pour
  des analyses.
