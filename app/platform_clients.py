"""Clients Databricks et pool de connexions Lakebase (renouvellement du jeton OAuth + traçage SQL).

Ce module est la « plomberie » de l'application :
  * toutes les lectures / écritures de mémoire (LangGraph) et du catalogue passent par le pool psycopg vers
    notre projet Lakebase, via TracingCursor qui enregistre chaque requête SQL dans la trace du tour ;
  * les appels REST (embeddings du serving endpoint) passent par W_TRACED et sont tracés eux aussi ;
  * l'authentification Postgres se fait par jeton OAuth Lakebase (pas de mot de passe à stocker).

Deux WorkspaceClient :
  W_INFRA  : non tracé (génération du jeton Postgres, lecture de l'endpoint), pour ne pas polluer l'inspecteur ;
  W_TRACED : chaque appel REST est ajouté à la trace du tour en cours (embeddings).
Dans une Databricks App, les deux s'authentifient avec le service principal de l'App ; en local,
avec le profil de la CLI Databricks (variable DATABRICKS_CONFIG_PROFILE).
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any

import psycopg
from databricks.sdk import WorkspaceClient
from psycopg import sql as psql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

import config
import tracing

LOCAL = not os.getenv("DATABRICKS_APP_NAME")  # DATABRICKS_APP_NAME n'existe que dans une App déployée
_profile = os.getenv("DATABRICKS_CONFIG_PROFILE") if LOCAL else None
W_INFRA = WorkspaceClient(profile=_profile) if _profile else WorkspaceClient()
W_TRACED = WorkspaceClient(profile=_profile) if _profile else WorkspaceClient()
HOST = W_INFRA.config.host.rstrip("/")

# ---------------------------------------------------------------- appels REST tracés (embeddings)
_raw_do = W_TRACED.api_client.do


def _traced_do(method: str, path: str = "", *args: Any, **kwargs: Any) -> Any:
    """Enveloppe api_client.do : exécute l'appel REST puis l'ajoute à la trace (méthode, chemin, corps, durée).

    C'est ainsi que l'inspecteur affiche les appels au modèle d'embeddings (classés « embedding »).
    """
    t = tracing.current()
    t0 = time.perf_counter()
    status = "ok"
    try:
        return _raw_do(method, path, *args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        status = f"error: {str(exc)[:160]}"
        raise
    finally:
        if t is not None:
            body = kwargs.get("body")
            kind = "embedding" if "/serving-endpoints/" in path else "rest"
            t.add(kind, method=method, path=path, query=tracing.summarize(kwargs.get("query")),
                  body=tracing.summarize(body), ms=round((time.perf_counter() - t0) * 1000, 1), status=status)


W_TRACED.api_client.do = _traced_do  # type: ignore[method-assign]  # toutes les requêtes de W_TRACED sont tracées

# ---------------------------------------------------------------- Lakebase (mémoire de l'agent + catalogue)
_tok_lock = threading.Lock()
_tok: dict[str, Any] = {"value": None, "ts": 0.0}


def _db_token() -> str:
    """Jeton OAuth Postgres pour notre projet Lakebase (sert de mot de passe à la connexion).

    Un jeton vit 60 minutes : on le régénère au bout de 40 minutes, pour que les nouvelles connexions
    du pool reçoivent toujours un jeton valide. Pas de mot de passe statique à stocker.
    """
    with _tok_lock:
        if not _tok["value"] or time.time() - _tok["ts"] > 40 * 60:  # un jeton vit 60 min
            cred = W_INFRA.postgres.generate_database_credential(endpoint=config.LB_ENDPOINT)
            _tok.update(value=cred.token, ts=time.time())
        return _tok["value"]


def _db_user() -> str:
    """Rôle Postgres utilisé : le client id du service principal (App) ou votre e-mail (en local)."""
    if not LOCAL:
        return os.environ["DATABRICKS_CLIENT_ID"]  # le rôle Postgres du SP de l'App = son client id
    return W_INFRA.current_user.me().user_name


class TracingCursor(psycopg.Cursor):
    """Curseur psycopg qui enregistre chaque requête (texte, paramètres résumés, durée, lignes) dans la trace.

    Comme LangGraph (PostgresSaver, PostgresStore) utilise ce curseur, l'inspecteur montre exactement
    les requêtes SQL générées par la bibliothèque : INSERT dans checkpoints, recherche pgvector, etc.
    """

    def _record(self, query: Any, params: Any, t0: float, many: int | None = None) -> None:
        """Ajoute la requête exécutée à la trace du tour en cours (si un tour est en cours)."""
        t = tracing.current()
        if t is None:
            return
        try:
            text = query.as_string(self) if isinstance(query, psql.Composable) else (
                query.decode() if isinstance(query, bytes) else str(query))
        except Exception:  # noqa: BLE001
            text = str(query)
        text = tracing.clean_sql(text)
        if not text:  # sonde de santé du pool (check_connection = requête vide) : sans intérêt
            return
        ev = {"sql": text, "ms": round((time.perf_counter() - t0) * 1000, 1)}
        if many is not None:
            ev["batch"] = many
            ev["params"] = tracing.summarize(params[0]) if params else None
        else:
            ev["params"] = tracing.summarize(params)
            try:
                ev["rows"] = self.rowcount
            except Exception:  # noqa: BLE001
                pass
        t.add("sql", **ev)

    def execute(self, query, params=None, **kwargs):  # type: ignore[override]
        """Exécute une requête, puis la trace (même en cas d'erreur)."""
        t0 = time.perf_counter()
        try:
            return super().execute(query, params, **kwargs)
        finally:
            self._record(query, params, t0)

    def executemany(self, query, params_seq, **kwargs):  # type: ignore[override]
        """Exécute une requête en lot (ex. écritures de checkpoint), tracée comme un seul événement."""
        params_seq = list(params_seq)
        t0 = time.perf_counter()
        try:
            return super().executemany(query, params_seq, **kwargs)
        finally:
            self._record(query, params_seq, t0, many=len(params_seq))


class LakebaseConnection(psycopg.Connection):
    """Connexion psycopg qui s'authentifie avec un jeton OAuth Lakebase fraîchement généré."""

    @classmethod
    def connect(cls, conninfo: str = "", **kwargs):  # type: ignore[override]
        """Injecte le jeton courant comme mot de passe à chaque ouverture de connexion."""
        kwargs["password"] = _db_token()
        return super().connect(conninfo, **kwargs)


_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()


def pool() -> ConnectionPool:
    """Pool de connexions partagé vers notre projet Lakebase (créé au premier appel).

    Points notables :
      * search_path = langgraph : les tables sans schéma de LangGraph (checkpoints, store...) vont dans « langgraph » ;
      * autocommit + prepare_threshold=0 : réglages attendus par langgraph-checkpoint-postgres ;
      * max_lifetime 45 min : une connexion ne survit pas au-delà de la validité de son jeton ;
      * check_connection : valide une connexion avant de la prêter (l'endpoint peut s'être mis en veille).
    """
    global _pool
    with _pool_lock:
        if _pool is None:
            host = W_INFRA.postgres.get_endpoint(name=config.LB_ENDPOINT).status.hosts.host
            _pool = ConnectionPool(
                conninfo=f"host={host} dbname={config.PG_DATABASE} user={_db_user()} sslmode=require",
                connection_class=LakebaseConnection,
                kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row,
                        "cursor_factory": TracingCursor, "options": "-c search_path=langgraph,public"},
                min_size=1, max_size=10, max_lifetime=45 * 60, max_idle=10 * 60,
                check=ConnectionPool.check_connection, open=False, name="lakebase")
            _pool.open(wait=True, timeout=60)
        return _pool


def query(sql_text: str, params: Any = None) -> list[dict]:
    """Exécute une requête SQL (tracée) et renvoie les lignes sous forme de dictionnaires."""
    with pool().connection() as conn, conn.cursor() as cur:
        cur.execute(sql_text, params)
        return cur.fetchall() if cur.description else []


def query_untraced(sql_text: str, params: Any = None) -> list[dict]:
    """Comme query(), mais hors trace : pour les écritures techniques de la démo (journal coach.turns)."""
    token = tracing._current.set(None)  # noqa: SLF001
    try:
        return query(sql_text, params)
    finally:
        tracing._current.reset(token)  # noqa: SLF001


def embed(texts: list[str]) -> list[list[float]]:
    """Embeddings qwen3 (1024 d) via le serving endpoint, tracés comme événements « embedding ».

    Utilisé par le PostgresStore pour indexer et rechercher les mémoires, et par l'outil search_products
    pour la recherche sémantique dans le catalogue.
    """
    r = W_TRACED.api_client.do("POST", f"/serving-endpoints/{config.EMBED_ENDPOINT}/invocations",
                               body={"input": texts})
    return [[float(x) for x in d["embedding"]] for d in sorted(r["data"], key=lambda d: d["index"])]


def vec_literal(v: list[float]) -> str:
    """Littéral pgvector « [0.1,0.2,...] » pour passer un vecteur en paramètre SQL."""
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"
