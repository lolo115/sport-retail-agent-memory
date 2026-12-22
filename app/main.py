"""Point d'entrée FastAPI de l'App « Coach Sport » (version self-managed) : l'API appelée par l'interface web.

Routes principales :
  POST /api/chat        un tour de conversation (agent LangGraph + mémoire Lakebase), avec la trace complète ;
  GET  /api/sessions    les sessions d'un client ;          GET /api/history  les messages d'une session ;
  GET  /api/memories    la mémoire long terme d'un client ;  POST /api/distill  distillation d'une session ;
  POST /api/forget      droit à l'oubli (effacement complet d'un client, en une transaction SQL) ;
  /api/explorer/...     requêtes SQL en lecture seule sur les tables Lakebase.
Les appels bloquants (LLM, SQL, embeddings) sont exécutés dans un thread (asyncio.to_thread) pour ne pas
bloquer le serveur pendant qu'un tour est en cours.
"""
from __future__ import annotations

import asyncio
import logging
import os
import pathlib
import time

os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")  # sans effet si MLflow n'est pas installé

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel  # noqa: E402

import agent  # noqa: E402
import config  # noqa: E402
import explorer  # noqa: E402
import memory_selfmanaged as sm  # noqa: E402
import platform_clients as pc  # noqa: E402
import tracing  # noqa: E402

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("coach")
STATIC = pathlib.Path(__file__).parent / "static"
app = FastAPI(title=config.APP_TITLE)


@app.on_event("startup")
def _startup() -> None:
    """Au démarrage, ouvre le pool Lakebase : l'App échoue tout de suite si son SP n'a pas accès à la base."""
    pc.pool()  # échec immédiat si le service principal de l'App ne peut pas joindre Lakebase
    log.info("Lakebase pool open")


def _check(actor: str) -> None:
    """Refuse un client inconnu. L'actor_id est fixé par l'application (liste des personas), jamais par le
    modèle : dans un vrai produit, il viendrait de l'identité authentifiée du client."""
    if actor not in config.PERSONA_BY_ID:
        raise HTTPException(400, "unknown persona")


class ChatIn(BaseModel):
    """Un message du client. Sans thread_id, une nouvelle session est créée."""

    actor_id: str
    thread_id: str | None = None
    message: str
    lang: str = "fr"
    memory_tools: bool = True


@app.get("/api/config")
def get_config() -> dict:
    """Configuration affichée par l'interface : personas, modèle, ressources Lakebase, édition du workspace."""
    return {
        "personas": config.PERSONAS,
        "llm": {"model": config.LLM_MODEL, "route": config.LLM_ROUTE, "label": config.LLM_LABEL, "api": config.LLM_API,
                "distill_model": config.DISTILL_MODEL},
        "embedding": config.EMBED_ENDPOINT, "host": pc.HOST, "edition": config.WORKSPACE_EDITION,
        "lakebase": {"project": config.LB_PROJECT, "endpoint": config.LB_ENDPOINT, "database": config.PG_DATABASE},
        "local": pc.LOCAL,
    }


@app.post("/api/chat")
async def chat(body: ChatIn) -> dict:
    """Un tour de conversation (voir agent.run_turn) : réponse + trace pour l'inspecteur."""
    _check(body.actor_id)
    if not body.message.strip():
        raise HTTPException(400, "empty message")
    try:
        return await asyncio.to_thread(agent.run_turn, body.actor_id, body.thread_id,
                                       body.message.strip()[:2000], body.lang, body.memory_tools)
    except Exception as exc:  # noqa: BLE001
        log.exception("chat failed")
        raise HTTPException(500, f"{type(exc).__name__}: {exc}") from exc


@app.get("/api/sessions")
async def sessions(actor_id: str) -> list[dict]:
    """Liste des sessions d'un client, tirée du journal coach.turns (une ligne par tour)."""
    _check(actor_id)
    rows = await asyncio.to_thread(pc.query_untraced, """
        SELECT thread_id, min(created_at) AS started, max(created_at) AS last_turn, count(*) AS turns,
               (array_agg(left(user_msg, 80) ORDER BY created_at))[1] AS first_message
        FROM coach.turns WHERE backend = 'selfmanaged' AND actor_id = %s
        GROUP BY thread_id ORDER BY last_turn DESC LIMIT 20""", (actor_id,))
    return [{**r, "started": r["started"].isoformat(), "last_turn": r["last_turn"].isoformat()} for r in rows]


@app.get("/api/history")
async def history(actor_id: str, thread_id: str) -> list[dict]:
    """Messages d'une session, relus depuis le checkpointer LangGraph (pour reprendre une session)."""
    _check(actor_id)
    return await asyncio.to_thread(agent.history, actor_id, thread_id)


@app.get("/api/memories")
async def memories(actor_id: str) -> list[dict]:
    """Mémoire long terme d'un client : ses fiches dans le PostgresStore."""
    _check(actor_id)
    return await asyncio.to_thread(sm.list_memories, actor_id)


class DistillIn(BaseModel):
    """Demande de distillation d'UNE session (thread_id obligatoire)."""

    actor_id: str
    thread_id: str | None = None
    lang: str = "fr"


@app.post("/api/distill")
async def distill(body: DistillIn) -> dict:
    """Distillation : un appel LLM transforme la session en faits durables, fusionnés dans la mémoire long terme.

    Synchrone (quelques secondes) ; voir memory_selfmanaged.distill. Pourrait aussi tourner dans un Job planifié.
    """
    _check(body.actor_id)
    if not body.thread_id:
        raise HTTPException(400, "thread_id required")
    t0 = time.perf_counter()
    try:
        res = await asyncio.to_thread(sm.distill, body.actor_id, body.thread_id, body.lang, agent.distill_llm())
    except Exception as exc:  # noqa: BLE001
        log.exception("distill failed")
        raise HTTPException(500, f"{type(exc).__name__}: {exc}") from exc
    res["ms"] = res.get("ms") or int((time.perf_counter() - t0) * 1000)
    return res


class ForgetIn(BaseModel):
    """Demande d'effacement RGPD d'un client."""

    actor_id: str


@app.post("/api/forget")
async def forget(body: ForgetIn) -> dict:
    """Droit à l'oubli : efface tout un client (sessions + mémoire) en UNE transaction SQL, avec audit.

    Renvoie aussi les requêtes exécutées, affichées dans l'onglet « Sécurité & RGPD ».
    """
    _check(body.actor_id)

    def _run():
        """Exécute l'effacement dans une trace, pour montrer chaque requête SQL dans l'interface."""
        trace, token = tracing.start("forget")
        try:
            res = sm.forget_actor(body.actor_id)
        finally:
            tracing.stop(token)
        res["events"] = trace.events
        res["ms"] = trace.elapsed_ms()
        return res
    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:  # noqa: BLE001
        log.exception("forget failed")
        raise HTTPException(500, f"{type(exc).__name__}: {exc}") from exc


@app.get("/api/explorer/queries")
def explorer_queries() -> list[dict]:
    """Catalogue des requêtes SQL prêtes à l'emploi de l'explorateur."""
    return explorer.QUERIES


class SqlIn(BaseModel):
    """Requête de l'explorateur : soit l'id d'une requête prête à l'emploi, soit un SQL libre en lecture seule."""

    query_id: str | None = None
    sql: str | None = None
    actor_id: str = "client-ines-lyon"
    thread_id: str | None = None
    text: str | None = None


@app.post("/api/explorer/sql")
async def explorer_sql(body: SqlIn) -> dict:
    """Exécute une requête de l'explorateur sur Lakebase, en transaction READ ONLY (voir explorer.run_sql).

    Le filtre sur le premier mot n'est qu'un garde-fou d'interface : la vraie protection est la transaction
    en lecture seule côté Postgres."""
    try:
        if body.query_id:
            return await asyncio.to_thread(explorer.run_canned, body.query_id, body.actor_id, body.thread_id, body.text)
        if not body.sql or not body.sql.lstrip().lower().startswith(("select", "with", "explain", "show", "table")):
            raise HTTPException(400, "read-only SELECT / WITH / EXPLAIN only")
        return await asyncio.to_thread(explorer.run_sql, body.sql)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"{type(exc).__name__}: {exc}") from exc


@app.get("/api/health")
def health() -> dict:
    """Sonde de santé : vérifie que l'App joint toujours Lakebase."""
    return {"ok": True, "db": pc.query_untraced("SELECT now() AS now")[0]["now"].isoformat()}


@app.middleware("http")
async def _no_stale_assets(request, call_next):
    """Oblige le navigateur à revalider les fichiers /static à chaque chargement (ETag : réponse 304 si inchangé).

    Sans cela, après un redéploiement, le navigateur peut garder l'ancien JavaScript en cache et afficher
    une interface périmée.
    """
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# Interface web (HTML + JavaScript sans étape de build).
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index() -> FileResponse:
    """Page d'accueil de l'interface (jamais mise en cache, pour voir tout de suite un nouveau déploiement)."""
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
