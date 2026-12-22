"""Test de bout en bout de l'App (déployée ou locale), avec la cliente Inès, puis effacement RGPD pour qu'elle
reparte vierge.

Ce que le test vérifie, dans l'ordre du parcours démo :
  1. session 1 : l'agent répond, LangGraph écrit des checkpoints, l'agent mémorise la pointure (store) ;
  2. distillation de la session ;
  3. nouvelle session : la mémoire est rappelée et l'agent utilise la pointure sans la redemander ;
  4. l'historique de la session 1 se relit depuis le checkpointer ;
  5. « oublie ma pointure » : l'agent appelle forget et la pointure disparaît de la mémoire ;
  6. effacement RGPD : plus aucune mémoire ni session pour Inès.

Usage : python scripts/test_deployed.py [url_de_base]
  (App déployée : jeton OAuth du profil APP_AUTH_PROFILE ; en local : aucun jeton)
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
ACTOR = "client-ines-lyon"


def call(method, path, body=None):
    """Appel HTTP à l'API de l'App, authentifié avec le jeton OAuth du profil."""
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {TOKEN}"} if TOKEN else {})})
    with urllib.request.urlopen(req, context=CTX, timeout=300) as r:
        return json.load(r)


def check(cond, msg):
    """Affiche PASS / FAIL et compte les échecs."""
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        check.failed += 1
check.failed = 0

print("santé :", call("GET", "/api/health"))
cfg = call("GET", "/api/config")
print("modèle :", cfg["llm"], "| édition :", cfg["edition"], "| local :", cfg["local"])
check(bool(cfg["llm"]["model"]), "configuration servie par l'App")
msgs = [p for p in cfg["personas"] if p["id"] == ACTOR][0]["prompts"]["fr"]

# 1. Session 1
r1 = call("POST", "/api/chat", {"actor_id": ACTOR, "message": msgs[0], "lang": "fr"})
print(f"tour 1 : {r1['latency_ms']} ms {r1['counts']} écritures={[(w['target'], w['op'], w['count']) for w in r1['writes']]}")
check(bool(r1["answer"]), "réponse en session 1")
check(any(w["target"] == "checkpoints" for w in r1["writes"]), "checkpoints insérés (mémoire court terme)")
check(any(w["target"] == "store" for w in r1["writes"]), "fait mémorisé dans langgraph.store (mémoire long terme)")
# 2. Distillation
d = call("POST", "/api/distill", {"actor_id": ACTOR, "thread_id": r1["thread_id"], "lang": "fr"})
check(d.get("status") == "done", f"distillation terminée ({json.dumps(d, ensure_ascii=False)[:120]})")
mem = call("GET", f"/api/memories?actor_id={ACTOR}")
check(any("38" in m["content"] for m in mem), f"la mémoire long terme contient la pointure ({len(mem)} fiches)")
# 3. Nouvelle session : rappel
r2 = call("POST", "/api/chat", {"actor_id": ACTOR, "message": msgs[2], "lang": "fr"})
print(f"nouvelle session : {r2['latency_ms']} ms, rappel={[m['path'] for m in r2['recalled']]}")
check(r2["thread_id"] != r1["thread_id"] and r2["recalled"], "la nouvelle session rappelle la mémoire")
check("38" in r2["answer"] or "38" in json.dumps(r2["events"]), "l'agent utilise la pointure 38 sans la redemander")
# 4. Historique
hist = call("GET", f"/api/history?actor_id={ACTOR}&thread_id={r1['thread_id']}")
check(len([h for h in hist if h["role"] == "user"]) >= 1, "historique de la session 1 relu depuis le checkpointer")
# 5. Oubli d'un fait
r3 = call("POST", "/api/chat", {"actor_id": ACTOR, "thread_id": r2["thread_id"], "message": msgs[3], "lang": "fr"})
tools = [e.get("tool") for e in r3["events"] if e["kind"] == "tool_start"]
mem = call("GET", f"/api/memories?actor_id={ACTOR}")
check("forget" in tools, f"l'agent appelle forget ({tools})")
check(not any("38" in m["content"] for m in mem), "la pointure a disparu de la mémoire")
# 6. Effacement RGPD
f = call("POST", "/api/forget", {"actor_id": ACTOR})
print("effacement :", f.get("deleted_rows"), f["ms"], "ms")
check(call("GET", f"/api/memories?actor_id={ACTOR}") == [], "plus aucune mémoire après effacement")
check(call("GET", f"/api/sessions?actor_id={ACTOR}") == [], "plus aucune session après effacement")
print("ÉCHECS :", check.failed)
sys.exit(1 if check.failed else 0)
