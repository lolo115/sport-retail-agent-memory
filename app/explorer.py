"""Explorateur de données en lecture seule : « ouvrir le capot » de la mémoire de l'agent.

Des requêtes SQL prêtes à l'emploi sur nos tables Lakebase : les checkpoints LangGraph (mémoire court terme),
le store et ses vecteurs (mémoire long terme), le journal de la démo et le catalogue. C'est l'argument
« la mémoire est une table » : on la requête, on la joint aux données métier, on l'analyse en SQL.
Un SQL libre est aussi possible, toujours dans une transaction en lecture seule.
"""
from __future__ import annotations

import time

import config
import platform_clients as pc

# Requêtes SQL de l'explorateur, groupées : short = mémoire court terme (checkpoints), long = mémoire long terme
# (store, vecteurs, recherche sémantique), ops = exploitation (volumétrie, tours, audit), business = catalogue.
# %(actor)s, %(thread)s, %(text)s et %(qvec)s sont remplacés par des paramètres SQL (jamais par concaténation).
QUERIES = [
    {"id": "threads", "group": "short", "title": {"fr": "Sessions (threads) du client", "en": "Customer sessions (threads)"},
     "sql": """SELECT t.thread_id, count(c.*) AS checkpoints,
       min(t.created_at) AS started, max(t.created_at) AS last_turn, count(DISTINCT t.turn_id) AS turns
FROM coach.turns t LEFT JOIN langgraph.checkpoints c ON c.thread_id = t.thread_id
WHERE t.backend = 'selfmanaged' AND t.actor_id = %(actor)s
GROUP BY t.thread_id ORDER BY last_turn DESC"""},
    {"id": "checkpoints", "group": "short", "title": {"fr": "Checkpoints d'une session", "en": "Checkpoints of a session"},
     "sql": """SELECT checkpoint_id, parent_checkpoint_id, metadata->>'source' AS source, (metadata->>'step')::int AS step,
       ARRAY(SELECT jsonb_object_keys(checkpoint->'channel_versions')) AS channels,
       pg_column_size(checkpoint) AS checkpoint_bytes
FROM langgraph.checkpoints WHERE thread_id = %(thread)s ORDER BY checkpoint_id DESC LIMIT 40"""},
    {"id": "blobs", "group": "short", "title": {"fr": "Blobs (valeurs des canaux, msgpack)", "en": "Blobs (channel values, msgpack)"},
     "sql": """SELECT channel, version, type, octet_length(blob) AS bytes
FROM langgraph.checkpoint_blobs WHERE thread_id = %(thread)s ORDER BY version DESC LIMIT 40"""},
    {"id": "writes", "group": "short", "title": {"fr": "Écritures intermédiaires (writes)", "en": "Pending writes"},
     "sql": """SELECT checkpoint_id, task_id, idx, channel, type, octet_length(blob) AS bytes
FROM langgraph.checkpoint_writes WHERE thread_id = %(thread)s ORDER BY checkpoint_id DESC, idx LIMIT 40"""},
    {"id": "memories", "group": "long", "title": {"fr": "Mémoire long terme du client (store)", "en": "Customer long-term memory (store)"},
     "sql": """SELECT key AS topic, value->>'text' AS facts, value->>'updated_by' AS updated_by, created_at, updated_at
FROM langgraph.store WHERE prefix = 'memories.' || %(actor)s ORDER BY key"""},
    {"id": "vectors", "group": "long", "title": {"fr": "Vecteurs de la mémoire (pgvector)", "en": "Memory vectors (pgvector)"},
     "sql": """SELECT key AS topic, field_name, vector_dims(embedding) AS dims,
       left(embedding::text, 70) || '...' AS embedding_head, updated_at
FROM langgraph.store_vectors WHERE prefix = 'memories.' || %(actor)s ORDER BY key"""},
    {"id": "semantic", "group": "long", "title": {"fr": "Recherche sémantique dans la mémoire", "en": "Semantic search in memory"},
     "needs_text": True,
     "sql": """SELECT v.key AS topic, round((1 - (v.embedding <=> %(qvec)s::vector))::numeric, 3) AS similarity,
       s.value->>'text' AS facts
FROM langgraph.store_vectors v JOIN langgraph.store s USING (prefix, key)
WHERE v.prefix = 'memories.' || %(actor)s
ORDER BY v.embedding <=> %(qvec)s::vector LIMIT 5"""},
    {"id": "all_actors", "group": "long", "title": {"fr": "Mémoire : tous les clients", "en": "Memory: all customers"},
     "sql": """SELECT split_part(prefix, '.', 2) AS actor_id, count(*) AS topics,
       sum(array_length(string_to_array(value->>'text', E'\\n'), 1)) AS facts, max(updated_at) AS last_update
FROM langgraph.store WHERE prefix LIKE 'memories.%%' GROUP BY 1 ORDER BY 1"""},
    {"id": "distillations", "group": "long", "title": {"fr": "Distillations (pipeline maison)", "en": "Distillations (self-managed pipeline)"},
     "sql": """SELECT created_at, thread_id, model, duration_ms, facts
FROM coach.distillations WHERE actor_id = %(actor)s ORDER BY created_at DESC LIMIT 10"""},
    {"id": "sizes", "group": "ops", "title": {"fr": "Volumétrie des tables", "en": "Table sizes"},
     "sql": """SELECT n.nspname || '.' || c.relname AS table_name, c.reltuples::bigint AS approx_rows,
       pg_size_pretty(pg_total_relation_size(c.oid)) AS total_size
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r','p') AND n.nspname IN ('langgraph','catalogue','coach')
ORDER BY pg_total_relation_size(c.oid) DESC"""},
    {"id": "turns", "group": "ops", "title": {"fr": "Tours de conversation (journal)", "en": "Chat turns (log)"},
     "sql": """SELECT created_at, actor_id, thread_id, left(user_msg, 60) AS user_msg, latency_ms,
       (trace->'counts'->>'sql')::int AS sql_stmts, (trace->'counts'->>'llm')::int AS llm_calls
FROM coach.turns ORDER BY created_at DESC LIMIT 25"""},
    {"id": "audit", "group": "ops", "title": {"fr": "Journal RGPD (audit)", "en": "GDPR audit log"},
     "sql": "SELECT created_at, actor_id, action, details FROM coach.audit ORDER BY created_at DESC LIMIT 20"},
    {"id": "catalogue", "group": "business", "title": {"fr": "Catalogue + stock (données métier)", "en": "Catalogue + stock (business data)"},
     "sql": """SELECT p.sku, p.brand, p.name_fr, p.price_eur, s.city, st.quantity
FROM catalogue.products p JOIN catalogue.stock st USING (sku) JOIN catalogue.stores s USING (store_id)
WHERE p.sport_fr ILIKE '%%' || %(text)s || '%%' OR p.name_fr ILIKE '%%' || %(text)s || '%%'
ORDER BY p.sku, s.city LIMIT 40""", "needs_text": True},
]
QUERY_BY_ID = {q["id"]: q for q in QUERIES}


def run_canned(qid: str, actor: str, thread: str | None, text: str | None) -> dict:
    """Exécute une requête prête à l'emploi ; pour la recherche sémantique, calcule d'abord l'embedding du texte."""
    q = QUERY_BY_ID[qid]
    params = {"actor": actor, "thread": thread or "", "text": text or ""}
    if "%(qvec)s" in q["sql"]:
        params["qvec"] = pc.vec_literal(pc.embed([text or "chaussures"])[0])
    return run_sql(q["sql"], params)


def run_sql(sql_text: str, params: dict | None = None, max_rows: int = 200) -> dict:
    """Exécution protégée : transaction READ ONLY + délai maximal de 8 s, 200 lignes au plus.

    Renvoie aussi le SQL « affichable » (paramètres substitués, vecteur masqué) pour que le présentateur
    puisse le copier dans psql.
    """
    t0 = time.perf_counter()
    with pc.pool().connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SET LOCAL statement_timeout = '8s'")
                cur.execute(sql_text, params or None)
                cols = [d.name for d in cur.description] if cur.description else []
                rows = cur.fetchmany(max_rows) if cur.description else []
    shown = sql_text
    for k, v in (params or {}).items():
        if k == "qvec":
            v = "<query embedding, 1024 d>"
        shown = shown.replace(f"%({k})s", f"'{v}'")
    return {"columns": cols, "rows": [{c: _json(r[c]) for c in cols} for r in rows],
            "ms": round((time.perf_counter() - t0) * 1000, 1), "sql": shown.replace("%%", "%")}


def _json(v):
    """Convertit une valeur Postgres (dates, décimaux...) en valeur JSON affichable."""
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    if isinstance(v, (dict, list)):
        return v
    return str(v)
