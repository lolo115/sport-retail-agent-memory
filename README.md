# Coach Sport : mémoire d'agent self-managed sur Lakebase / self-managed agent memory on Lakebase

Démo d'un agent IA (LangGraph) qui se souvient de chaque client, avec toute sa mémoire dans des tables Postgres
de Lakebase, déployable sur Databricks Free Edition. Données fictives.
*Demo of an AI agent (LangGraph) that remembers each customer, with all its memory in Lakebase Postgres tables,
deployable on Databricks Free Edition. Fictitious data.*

- 🇫🇷 **Guide en français : [README.fr.md](README.fr.md)** : comment l'application est construite, déploiement sur
  Free Edition pas à pas, limites.
- 🇬🇧 **English guide: [README.en.md](README.en.md)**: how the app is built, step-by-step deployment on Free Edition,
  limitations.

Démarrage rapide / quick start (une fois connecté avec la CLI Databricks / once logged in with the Databricks CLI) :

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.in
./deploy.sh all
```

Prérequis techniques (modèles, environnement) / technical requirements (models, environment) : [docs/NOTES-PRESENTATEUR.md](docs/NOTES-PRESENTATEUR.md).
