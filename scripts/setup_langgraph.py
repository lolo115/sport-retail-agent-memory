"""Crée les tables LangGraph (PostgresSaver + PostgresStore avec index pgvector) dans le schéma langgraph.

À exécuter une fois, en tant que propriétaire du projet Lakebase : ce sont les bibliothèques LangGraph elles-mêmes
qui créent leurs tables (setup()), avec leur propre suivi de migrations. Le service principal de l'App n'a
ensuite que des droits de lecture / écriture sur ces tables (sql/02_grants_app.sql).
"""
import pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from common import connect
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.store.postgres import PostgresStore

with connect() as conn:
    conn.execute("SET search_path = langgraph, public")  # les tables sans schéma de LangGraph vont dans « langgraph »
    # Les embeddings ne servent pas à la création des tables : une fonction factice de la bonne dimension suffit.
    PostgresSaver(conn).setup()
    PostgresStore(conn, index={"dims": 1024, "embed": lambda texts: [[0.0] * 1024 for _ in texts],
                               "fields": ["text"]}).setup()
    rows = conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='langgraph' ORDER BY 1").fetchall()
    print([r[0] for r in rows])
    print(conn.execute("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname='langgraph' AND tablename='store_vectors'").fetchall())
