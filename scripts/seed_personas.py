"""Pré-remplit l'historique de la démo via l'App : les messages scriptés de chaque client marqué seeded=True
(Camille, famille Le Goff), puis une distillation de chaque session.

Inès (seeded=False) n'est pas touchée : elle reste vierge pour la démo en direct.
Usage : python scripts/seed_personas.py [url_de_base]   (profil = DATABRICKS_PROFILE, « freetier » par défaut)
"""
import json, os, ssl, subprocess, sys, urllib.request

PROFILE = os.getenv("DATABRICKS_PROFILE", "freetier")
BASE = sys.argv[1] if len(sys.argv) > 1 else os.environ["APP_URL"]


def _oauth_token() -> str | None:
    """Jeton OAuth pour appeler l'App déployée (le proxy des Apps refuse les jetons d'accès personnels).

    Profil utilisé : APP_AUTH_PROFILE (un profil OAuth, ex. créé par `databricks auth login`), sinon PROFILE.
    En local (http://127.0.0.1...), aucun jeton n'est nécessaire : None.
    """
    if BASE.startswith("http://127.0.0.1") or BASE.startswith("http://localhost"):
        return None
    prof = os.getenv("APP_AUTH_PROFILE", PROFILE)
    return json.loads(subprocess.check_output(["databricks", "auth", "token", "-p", prof, "-o", "json"]))["access_token"]


TOKEN = _oauth_token()
# Certificats : ceux du système, ou le fichier indiqué par REQUESTS_CA_BUNDLE (réseau d'entreprise avec proxy TLS).
CA = os.getenv("REQUESTS_CA_BUNDLE")
CTX = ssl.create_default_context(cafile=CA) if CA and os.path.exists(CA) else ssl.create_default_context()


def call(method, path, body=None):
    """Appel HTTP à l'API de l'App, authentifié avec le jeton OAuth du profil."""
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {TOKEN}"} if TOKEN else {})})
    with urllib.request.urlopen(req, context=CTX, timeout=300) as r:
        return json.load(r)


cfg = call("GET", "/api/config")
for persona in [p for p in cfg["personas"] if p.get("seeded")]:
    # Ré-exécutable : un client qui a déjà une mémoire n'est pas pré-rempli une deuxième fois.
    if call("GET", f"/api/memories?actor_id={persona['id']}"):
        print(f"{persona['id']:30} déjà pré-rempli, ignoré")
        continue
    thread = None
    for msg in persona["prompts"]["fr"]:
        r = call("POST", "/api/chat", {"actor_id": persona["id"], "thread_id": thread, "message": msg, "lang": "fr"})
        thread = r["thread_id"]
        print(f"{persona['id']:30} {r['latency_ms']:>6} ms  {r['answer'][:70]!r}")
    d = call("POST", "/api/distill", {"actor_id": persona["id"], "thread_id": thread})
    print("   distillation :", json.dumps(d, ensure_ascii=False)[:160])
