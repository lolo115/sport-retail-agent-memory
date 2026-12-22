"""Prépare la base Postgres de l'application, sans avoir besoin du client psql.

Usage :
    python scripts/setup_database.py schema            crée la base agent_memory (si besoin) et applique sql/01_schema.sql
    python scripts/setup_database.py grants <sp-id>    donne au service principal de l'App ses droits (sql/02_grants_app.sql)

Les deux commandes se connectent avec votre identité (profil de la CLI Databricks, jeton OAuth Lakebase) :
vous êtes le propriétaire du projet Lakebase, c'est donc vous qui créez les objets et accordez les droits.
Les deux commandes sont ré-exécutables sans risque (IF NOT EXISTS, GRANT idempotents).
"""
import pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from common import DB, connect

SQL = pathlib.Path(__file__).parents[1] / "sql"


def schema() -> None:
    """Crée la base (connexion à la base par défaut databricks_postgres), puis applique le schéma."""
    with connect("databricks_postgres") as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{DB}"')  # CREATE DATABASE n'accepte pas de paramètre lié
            print(f"base {DB} créée")
    with connect() as conn:
        # Sans paramètre, psycopg envoie le fichier tel quel : plusieurs instructions, blocs DO $$ ... $$ compris.
        conn.execute((SQL / "01_schema.sql").read_text())
    print("schéma appliqué : schémas langgraph, catalogue, coach")


def grants(sp: str) -> None:
    """Rôle Postgres du service principal de l'App + droits de lecture / écriture (moindre privilège).

    Le fichier SQL utilise la syntaxe de variables de psql (:'sp' et :"sp") ; on la remplace ici par l'identifiant
    du service principal, après avoir vérifié que c'est bien un UUID (aucune injection possible).
    """
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", sp):
        raise SystemExit(f"identifiant de service principal invalide : {sp!r}")
    text = (SQL / "02_grants_app.sql").read_text().replace(":'sp'", f"'{sp}'").replace(':"sp"', f'"{sp}"')
    with connect() as conn:
        conn.execute(text)
    print(f"droits accordés au service principal {sp}")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "schema":
        schema()
    elif len(sys.argv) == 3 and sys.argv[1] == "grants":
        grants(sys.argv[2])
    else:
        sys.exit(__doc__)
