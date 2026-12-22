#!/usr/bin/env bash
# Installation et déploiement de « Coach Sport » (mémoire d'agent self-managed sur Lakebase) sur Databricks Free Edition.
# Installation and deployment of "Coach Sport" (self-managed agent memory on Lakebase) on Databricks Free Edition.
#
#   ./deploy.sh check           vérifie les prérequis (CLI, connexion, Python, venv)     / checks prerequisites
#   ./deploy.sh all             tout en une fois : create-project + setup + deploy + seed / everything at once
#   ./deploy.sh create-project  crée le projet Lakebase (un seul par compte Free Edition)  / creates the Lakebase project
#   ./deploy.sh setup           base, schéma, catalogue, tables LangGraph, App, droits    / database, data, app, grants
#   ./deploy.sh deploy          envoie le code de l'App et la (re)déploie                 / uploads the code, (re)deploys
#   ./deploy.sh seed            historique de démo pour Camille et la famille Le Goff     / demo history
#   ./deploy.sh test            test de bout en bout de l'App déployée                    / end-to-end test
#   ./deploy.sh start | stop | status   démarrer, arrêter, état de l'App                  / start, stop, app status
#   ./deploy.sh local           lance l'App sur http://127.0.0.1:8794 (votre identité)    / runs the app locally
#
# Variables : DATABRICKS_PROFILE (profil de la CLI, défaut « freetier »), APP (nom de l'App, défaut
# « sport-retail-agent-memory »), PY (Python du venv, défaut ./.venv/bin/python).
set -euo pipefail
cd "$(dirname "$0")"
P=${DATABRICKS_PROFILE:-freetier}
APP=${APP:-sport-retail-agent-memory}
PROJECT=${LB_PROJECT:-sport-retail-agent-memory}
PY=${PY:-./.venv/bin/python}
LLM=databricks-qwen35-122b-a10b                  # modèle de l'agent        / agent model
DISTILL=databricks-qwen3-next-80b-a3b-instruct   # modèle de la distillation / distillation model
EMBED=databricks-qwen3-embedding-0-6b            # modèle d'embeddings      / embedding model
export DATABRICKS_PROFILE=$P LB_PROJECT=$PROJECT

say() { printf '\n\033[1;32m== %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31mERREUR / ERROR : %s\033[0m\n' "$*" >&2; exit 1; }
json() { python3 -c "import json,sys; print(json.load(sys.stdin)$1)"; }
app_url() { databricks apps get "$APP" -p "$P" -o json | json '["url"]'; }

check() {
  say "Vérification des prérequis / Checking prerequisites"
  command -v databricks >/dev/null || die "CLI Databricks introuvable / Databricks CLI not found (README, étape 2 / step 2)"
  databricks postgres -h >/dev/null 2>&1 || die "CLI trop ancienne : mettez-la à jour / CLI too old: please upgrade it"
  databricks current-user me -p "$P" >/dev/null 2>&1 || die "profil « $P » non connecté / profile \"$P\" not logged in: databricks auth login --host <url> --profile $P"
  [ -x "$PY" ] || die "venv introuvable / venv not found: python3 -m venv .venv && .venv/bin/pip install -r requirements.in"
  "$PY" -c "import sys; assert sys.version_info >= (3, 10)" 2>/dev/null || die "Python 3.10+ requis / required"
  "$PY" -c "import psycopg, langgraph, databricks.sdk" 2>/dev/null || die "dépendances manquantes / missing packages: .venv/bin/pip install -r requirements.in"
  echo "OK : $(databricks current-user me -p "$P" -o json | json '["userName"]') sur / on $(databricks auth describe -p "$P" 2>/dev/null | sed -n 's/^Host: //p')"
}

create_project() {
  say "Projet Lakebase « $PROJECT » / Lakebase project \"$PROJECT\""
  if databricks postgres get-project "projects/$PROJECT" -p "$P" >/dev/null 2>&1; then
    echo "déjà présent / already exists"
  else
    # Opération longue (environ une minute) : la CLI attend la fin. / Long-running: the CLI waits for completion.
    databricks postgres create-project "$PROJECT" -p "$P" \
      --json '{"spec":{"display_name":"Coach Sport - agent memory (self-managed)","pg_version":17}}' >/dev/null
    echo "créé / created (branche / branch production, compute primary)"
  fi
}

setup() {
  say "1/4 Base de données et schéma / Database and schema"
  "$PY" scripts/setup_database.py schema
  say "2/4 Catalogue fictif et tables LangGraph / Fictitious catalogue and LangGraph tables"
  "$PY" scripts/load_catalogue.py
  "$PY" scripts/setup_langgraph.py >/dev/null && echo "tables LangGraph prêtes / LangGraph tables ready"
  say "3/4 Databricks App « $APP » / Databricks App \"$APP\""
  if ! databricks apps get "$APP" -p "$P" >/dev/null 2>&1; then
    # Les trois endpoints de modèles sont déclarés comme « ressources » : l'App reçoit le droit de les appeler.
    # The three model endpoints are declared as app "resources": the app gets permission to call them.
    databricks apps create -p "$P" --json "{\"name\":\"$APP\",\"description\":\"Coach Sport - self-managed agent memory on Lakebase (demo)\",
      \"resources\":[{\"name\":\"llm\",\"serving_endpoint\":{\"name\":\"$LLM\",\"permission\":\"CAN_QUERY\"}},
                     {\"name\":\"distill\",\"serving_endpoint\":{\"name\":\"$DISTILL\",\"permission\":\"CAN_QUERY\"}},
                     {\"name\":\"embeddings\",\"serving_endpoint\":{\"name\":\"$EMBED\",\"permission\":\"CAN_QUERY\"}}]}" >/dev/null
    echo "créée / created"
  else
    echo "déjà présente / already exists"
  fi
  SP=$(databricks apps get "$APP" -p "$P" -o json | json '["service_principal_client_id"]')
  say "4/4 Droits du service principal de l'App / App service principal permissions"
  # Plateforme : le droit d'utiliser le projet Lakebase. / Platform: permission to use the Lakebase project.
  databricks api patch "/api/2.0/permissions/database-projects/$PROJECT" -p "$P" \
    --json "{\"access_control_list\":[{\"service_principal_name\":\"$SP\",\"permission_level\":\"CAN_USE\"}]}" >/dev/null
  # Données : un rôle Postgres et des GRANT. / Data: a Postgres role and GRANTs.
  "$PY" scripts/setup_database.py grants "$SP"
}

deploy() {
  say "Déploiement de l'App / Deploying the app"
  ME=$(databricks current-user me -p "$P" -o json | json '["userName"]')
  WS=/Workspace/Users/$ME/$APP   # dossier du workspace qui contient le code de l'App / workspace folder holding the code
  find app -name "__pycache__" -prune -exec rm -rf {} +
  databricks sync app "$WS" --full -p "$P"
  # « sync --full » fait du dossier du workspace un miroir exact de app/ : il supprime les guides déposés à côté.
  # On les renvoie donc à chaque déploiement, pour qu'ils restent lisibles dans le workspace.
  # "sync --full" mirrors app/ exactly and removes the guides stored next to it: re-upload them on every deploy.
  databricks workspace mkdirs "$WS/docs" -p "$P"
  for f in README.md README.fr.md README.en.md docs/NOTES-PRESENTATEUR.md; do
    [ -f "$f" ] && databricks workspace import "$WS/$f" --file "$f" --format RAW --overwrite -p "$P"
  done
  databricks apps deploy "$APP" --source-code-path "$WS" -p "$P" >/dev/null
  echo "OK : $(app_url)"
  echo "Guides / guides : $WS/README.fr.md, $WS/README.en.md"
}

case "${1:-help}" in
check) check ;;
create-project) check; create_project ;;
setup) check; setup ;;
deploy) check; deploy ;;
all) check; create_project; setup; deploy
     say "Historique de démo / Demo history"; "$PY" scripts/seed_personas.py "$(app_url)"
     say "Terminé / Done : $(app_url)" ;;
seed) "$PY" scripts/seed_personas.py "$(app_url)" ;;
test) "$PY" scripts/test_deployed.py "$(app_url)" ;;
start) databricks apps start "$APP" -p "$P" >/dev/null && echo "démarrée / started : $(app_url)" ;;
stop) databricks apps stop "$APP" -p "$P" >/dev/null && echo "arrêtée / stopped" ;;
status) databricks apps get "$APP" -p "$P" -o json | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['url'], '|', d.get('app_status',{}).get('state'), '|', d.get('compute_status',{}).get('state'))" ;;
local) PYA=$(python3 -c "import os,sys; print(os.path.abspath(sys.argv[1]))" "$PY")
       cd app && DATABRICKS_CONFIG_PROFILE=$P "$PYA" -m uvicorn main:app --host 127.0.0.1 --port 8794 ;;
*) sed -n 2,17p "$0" ;;
esac
