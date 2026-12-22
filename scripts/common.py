"""Fonctions partagées par les scripts d'installation (exécutés depuis un poste, avec un profil de la CLI Databricks).

Le profil par défaut est « freetier » (workspace Databricks Free Edition) ; DATABRICKS_PROFILE permet d'en changer.
La connexion Postgres utilise un jeton OAuth Lakebase généré à la volée, avec l'identité du profil
(le propriétaire du projet), jamais un mot de passe stocké.
"""
import json, os, subprocess

PROFILE = os.getenv("DATABRICKS_PROFILE", "freetier")
PROJECT = os.getenv("LB_PROJECT", "sport-retail-agent-memory")
ENDPOINT = f"projects/{PROJECT}/branches/production/endpoints/primary"
DB = "agent_memory"


def _cli(*args):
    """Appelle la CLI Databricks et renvoie sa sortie JSON."""
    return json.loads(subprocess.check_output(["databricks", *args, "-p", PROFILE, "-o", "json"]))


def connect(dbname: str = DB):
    """Connexion psycopg au projet Lakebase (hôte de l'endpoint + jeton OAuth du profil courant)."""
    import psycopg
    host = _cli("postgres", "get-endpoint", ENDPOINT)["status"]["hosts"]["host"]
    token = _cli("postgres", "generate-database-credential", ENDPOINT)["token"]
    user = _cli("current-user", "me")["userName"]
    return psycopg.connect(host=host, dbname=dbname, user=user, password=token, sslmode="require",
                           autocommit=True)
