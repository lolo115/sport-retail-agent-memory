"""L'agent LangGraph « Coach Sport » et l'exécution d'un tour de conversation, entièrement tracée.

Architecture d'un tour (voir run_turn) :
  1. RAPPEL     : recherche sémantique (pgvector) dans la mémoire long terme du client ; les faits trouvés sont
                  injectés dans le prompt système. C'est ce qui permet à l'agent de « se souvenir » d'une session
                  à l'autre, sans que le client répète ses informations.
  2. AGENT      : un graphe LangGraph standard (langchain.agents.create_agent) avec :
                    * un checkpointer PostgresSaver (mémoire court terme : l'historique de la session) ;
                    * les outils catalogue (search_products, check_stock) ;
                    * les outils mémoire (remember, recall_memory, forget, list_all_memories) sur PostgresStore.
  3. JOURNAL    : la trace du tour (requêtes SQL, appels LLM, outils) est enregistrée dans coach.turns.
Tout est stocké dans NOTRE projet Lakebase : aucune dépendance à un service de mémoire managé.
"""
from __future__ import annotations

import re
import time
import uuid
from collections import Counter
from typing import Any

import httpx
from langchain_openai import ChatOpenAI
from langchain.agents import create_agent
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.errors import GraphRecursionError

import config
import memory_selfmanaged as sm
import platform_clients as pc
import tracing
from catalogue_tools import catalogue_tools

_llm: ChatOpenAI | None = None  # client LLM unique, créé au premier appel


class _DatabricksAuth(httpx.Auth):
    """Ajoute à chaque requête HTTP les identifiants Databricks (OAuth du service principal de l'App, ou profil CLI en local)."""

    def auth_flow(self, request):
        for k, v in pc.W_INFRA.config.authenticate().items():
            request.headers[k] = v
        yield request


def llm() -> ChatOpenAI:
    """Client du modèle de langage, via une API compatible OpenAI exposée par Databricks.

    Deux routes possibles (variable LLM_API, voir config.py) :
      * « serving » (Free Edition) : endpoint Foundation Model API de Model Serving,
        POST <host>/serving-endpoints/chat/completions avec model = nom de l'endpoint ;
      * « gateway » (workspace standard) : model service Unity AI Gateway, POST <host>/ai-gateway/mlflow/v1/...
    Dans les deux cas, le client langchain-openai standard suffit : il est authentifié avec les identifiants
    Databricks (_DatabricksAuth), sans clé d'API à gérer. La distillation utilise un autre modèle (distill_llm).
    """
    global _llm
    if _llm is None:
        base = f"{pc.HOST}/ai-gateway/mlflow/v1" if config.LLM_API == "gateway" else f"{pc.HOST}/serving-endpoints"
        _llm = ChatOpenAI(model=config.LLM_MODEL, base_url=base, api_key="databricks",
                          http_client=httpx.Client(auth=_DatabricksAuth(), timeout=120), max_tokens=4000,
                          max_retries=2)  # 4000 : les modèles « à raisonnement » (Qwen3.5) consomment des jetons avant de répondre
    return _llm


_distill_llm: ChatOpenAI | None = None  # client du modèle de distillation, créé au premier appel


def distill_llm() -> ChatOpenAI:
    """Client du modèle de DISTILLATION (config.DISTILL_MODEL), même route et même authentification que llm().

    Un modèle distinct de celui de l'agent : la distillation est une simple extraction en JSON, sans outil ;
    un modèle sans raisonnement la fait en ~1 s, là où le modèle de l'agent raisonne longuement (voir config.py).
    """
    global _distill_llm
    if _distill_llm is None:
        base = f"{pc.HOST}/ai-gateway/mlflow/v1" if config.LLM_API == "gateway" else f"{pc.HOST}/serving-endpoints"
        _distill_llm = ChatOpenAI(model=config.DISTILL_MODEL, base_url=base, api_key="databricks",
                                  http_client=httpx.Client(auth=_DatabricksAuth(), timeout=120), max_tokens=1500,
                                  max_retries=2)
    return _distill_llm


# Prompt système, en FR et EN. {facts} reçoit les faits rappelés depuis la mémoire long terme au début du tour
# (voir run_turn, étape 1). Les règles « mémoire » disent au modèle QUAND écrire (remember) et COMMENT oublier
# (lire la ligne exacte, puis forget) : c'est la partie « comportement » de la mémoire, propre à l'application.
SYSTEM = {
    "fr": """Tu es « Coach Sport », conseiller sportif et vendeur expert d'une enseigne de sport (démo, données fictives).
Client actuel : {name} (identifiant {actor}).
Règles :
- Réponds en français, de façon chaleureuse et concise (120 mots maximum), avec des listes courtes.
- Pour recommander des produits, utilise search_products puis cite 2 ou 3 produits maximum avec leur SKU et leur prix.
- Vérifie le stock avec check_stock dans le magasin habituel du client quand c'est utile.
- Mémoire long terme : quand le client donne une information durable (sport, niveau, pointure, taille, ville ou magasin,
  objectif daté, budget, préférences, équipement possédé), enregistre-la tout de suite avec l'outil de mémoire
  « remember » (topic parmi : profil, preferences, projets, achats). Un fait par appel, formulé en français.
- Si le client demande d'oublier une information : appelle d'abord recall_memory (ou list_all_memories s'il ne trouve
  rien) pour lire la ligne exacte, puis « forget » avec cette ligne telle qu'affichée et son sujet (ex. profil).
  Si ça échoue deux fois, dis-le simplement au client.
- N'invente jamais de produit : uniquement ceux renvoyés par search_products.

Ce que tu sais déjà de ce client (mémoire long terme, recherche automatique en début de tour) :
{facts}""",
    "en": """You are "Sport Coach", an expert sports advisor and salesperson at a sporting goods retailer (demo, fictitious data).
Current customer: {name} (id {actor}).
Rules:
- Answer in English, warm and concise (120 words max), with short lists.
- To recommend products, call search_products and quote 2 or 3 products at most with their SKU and price
  (product data is returned in English).
- Check stock with check_stock in the customer's usual store when useful.
- Long-term memory: when the customer gives a durable fact (sport, level, shoe size, clothing size, city or store, dated
  goal, budget, preferences, equipment owned), save it right away with the "remember" memory tool (topic among:
  profil, preferences, projets, achats). One fact per call, written in English.
- If the customer asks you to forget something: first call recall_memory (or list_all_memories if it finds nothing) to
  read the exact line, then call "forget" with that line as shown and its topic (e.g. profil).
  If it fails twice, just tell the customer.
- Never invent products: only those returned by search_products.

What you already know about this customer (long-term memory, searched automatically at the start of the turn):
{facts}""",
}
NO_FACTS = {"fr": "(rien pour l'instant)", "en": "(nothing yet)"}


class TraceCallback(BaseCallbackHandler):
    """Callback LangChain : ajoute à la trace du tour les appels LLM et les appels d'outils
    (durées, jetons consommés, entrées / sorties des outils), affichés dans l'inspecteur."""

    def __init__(self, trace: tracing.Trace) -> None:
        self.trace = trace
        self.starts: dict[Any, float] = {}

    def on_chat_model_start(self, serialized, messages, *, run_id, **kw):  # noqa: D401
        """Début d'un appel au modèle : on note l'heure pour mesurer sa durée."""
        self.starts[run_id] = time.perf_counter()

    def on_llm_end(self, response, *, run_id, **kw):
        """Fin d'un appel au modèle : durée, jetons et outils demandés par le modèle."""
        ms = round((time.perf_counter() - self.starts.pop(run_id, time.perf_counter())) * 1000, 1)
        gen = response.generations[0][0] if response.generations and response.generations[0] else None
        msg = getattr(gen, "message", None)
        usage = getattr(msg, "usage_metadata", None) or {}
        calls = [c["name"] for c in (getattr(msg, "tool_calls", None) or [])]
        self.trace.add("llm", model=config.LLM_MODEL, route=config.LLM_ROUTE, ms=ms,
                       input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"),
                       tool_calls=calls)

    def on_tool_start(self, serialized, input_str, *, run_id, inputs=None, **kw):
        """Début d'un appel d'outil (catalogue ou mémoire) et ses arguments."""
        self.starts[run_id] = time.perf_counter()
        self.trace.add("tool_start", tool=serialized.get("name"), input=tracing.summarize(inputs or input_str))

    def on_tool_end(self, output, *, run_id, **kw):
        """Fin d'un appel d'outil : durée et résultat (tronqué)."""
        ms = round((time.perf_counter() - self.starts.pop(run_id, time.perf_counter())) * 1000, 1)
        text = getattr(output, "content", output)
        self.trace.add("tool_end", tool=kw.get("name"), ms=ms, output=tracing.summarize(str(text)[:600]))

    def on_tool_error(self, error, *, run_id, **kw):
        """Erreur d'un outil (affichée dans l'inspecteur)."""
        self.trace.add("tool_error", error=str(error)[:300])


def new_thread_id(actor: str) -> str:
    """Identifiant d'une nouvelle session (thread LangGraph), lisible : s-<client>-<date>-<aléa>.

    C'est la clé thread_id des tables de checkpoints : une session = un thread."""
    return f"s-{actor.removeprefix('client-')}-{time.strftime('%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"


def _text(msg: AIMessage) -> str:
    """Texte d'un message du modèle (son contenu peut être une liste de blocs : texte, raisonnement, outil)."""
    c = msg.content
    if isinstance(c, str):
        return c
    return "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")


def _facts_block(mem: list[dict], lang: str) -> str:
    """Met en forme les fiches rappelées pour le prompt système (« ce que tu sais déjà de ce client »)."""
    if not mem:
        return NO_FACTS[lang]
    return "\n".join(f"{m['path']}:\n" + "\n".join(f"  - {l.strip().lstrip('- ')}" for l in m["content"].splitlines()
                                                    if l.strip()) for m in mem)


# Repère la table visée par une écriture SQL (INSERT / UPDATE / DELETE).
_TABLE = re.compile(r"(?:INSERT INTO|UPDATE|DELETE FROM)\s+([a-z_\.\"]+)", re.I)


def writes_summary(events: list[dict]) -> list[dict]:
    """Résumé de ce que le tour a ÉCRIT dans Lakebase, groupé par table et par opération.

    C'est le tableau « écritures » de l'inspecteur : on y voit par exemple INSERT dans checkpoints,
    checkpoint_blobs et checkpoint_writes (la session), puis dans store / store_vectors (un fait mémorisé)."""
    c: Counter = Counter()
    for e in events:
        if e["kind"] == "sql":
            m = _TABLE.search(e["sql"])
            if m:
                verb = m.group(0).split()[0].upper()
                n = e.get("batch") or (e.get("rows") or 0)
                if n <= 0 and verb != "INSERT":  # ex. rafraîchissement de TTL du PostgresStore touchant 0 ligne
                    continue
                c[(f"{m.group(1).strip(chr(34))}", verb)] += max(n, 1)
    return [{"target": k[0], "op": k[1], "count": v} for k, v in sorted(c.items())]


def run_turn(actor: str, thread_id: str | None, message: str, lang: str, memory_tools_on: bool = True) -> dict:
    """Exécute UN tour de conversation et renvoie la réponse + la trace complète (pour l'inspecteur).

    Args:
        actor: identifiant du client (fixé par l'application, jamais par le modèle).
        thread_id: session à poursuivre ; None = nouvelle session.
        message: message du client.
        lang: « fr » ou « en » (langue de la réponse et des produits).
        memory_tools_on: False = agent sans outils mémoire (seul le rappel automatique reste actif) ;
            utile pour montrer la différence en démo.
    """
    lang = "en" if lang == "en" else "fr"
    persona = config.PERSONA_BY_ID[actor]
    thread_id = thread_id or new_thread_id(actor)
    trace, token = tracing.start("selfmanaged")
    try:
        # 1. Rappel : recherche sémantique pgvector dans la mémoire long terme du client.
        t0 = time.perf_counter()
        mem = sm.recall(actor, message)
        trace.add("step", name="recall", ms=round((time.perf_counter() - t0) * 1000, 1), results=len(mem))
        # 2. Agent LangGraph : checkpointer Postgres (court terme) + outils catalogue + outils mémoire (long terme).
        checkpointer, cfg = sm.saver(), {"configurable": {"thread_id": thread_id}}
        mtools = sm.memory_tools(actor, thread_id)
        tools = catalogue_tools(lang) + (mtools if memory_tools_on else [])
        agent = create_agent(model=llm(), tools=tools, checkpointer=checkpointer,
                             system_prompt=SYSTEM[lang].format(name=persona["name"], actor=actor,
                                                               facts=_facts_block(mem, lang)))
        cfg.update(callbacks=[TraceCallback(trace)], recursion_limit=30)  # garde-fou : 30 étapes max par tour
        t1 = time.perf_counter()
        try:
            # LangGraph relit l'état de la session dans le checkpointer, exécute le graphe (modèle <-> outils),
            # puis écrit le nouvel état (un checkpoint par étape).
            result = agent.invoke({"messages": [HumanMessage(message)]}, cfg)
            answer = next((_text(m) for m in reversed(result["messages"]) if isinstance(m, AIMessage) and _text(m)), "")
        except GraphRecursionError:
            trace.add("step", name="recursion_limit", ms=round((time.perf_counter() - t1) * 1000, 1))
            answer = {"fr": "Désolé, je n'ai pas réussi à terminer cette action (trop d'étapes). Pouvez-vous reformuler ?",
                      "en": "Sorry, I couldn't complete this action (too many steps). Could you rephrase?"}[lang]
        trace.add("step", name="agent", ms=round((time.perf_counter() - t1) * 1000, 1))
        latency = trace.elapsed_ms()
    finally:
        tracing.stop(token)
    events = trace.events
    out = {
        "actor_id": actor, "thread_id": thread_id, "lang": lang, "answer": answer,
        "latency_ms": latency, "recalled": mem, "events": events, "writes": writes_summary(events),
        "counts": {
            "sql": sum(1 for e in events if e["kind"] == "sql"),
            "llm": sum(1 for e in events if e["kind"] == "llm"),
            "tools": sum(1 for e in events if e["kind"] == "tool_start"),
            "embedding": sum(1 for e in events if e["kind"] == "embedding"),
        },
        "state": sm.thread_stats(thread_id, actor),
    }
    import json
    # 3. Journal de la démo (hors trace) : liste des sessions, mesures de l'onglet Architecture, effacement RGPD.
    pc.query_untraced(
        "INSERT INTO coach.turns (backend, actor_id, thread_id, lang, user_msg, answer, latency_ms, trace)"
        " VALUES ('selfmanaged',%s,%s,%s,%s,%s,%s,%s)",
        (actor, thread_id, lang, message, answer, latency,
         json.dumps({k: out[k] for k in ("events", "writes", "counts", "recalled")}, default=str, ensure_ascii=False)))
    return out


def history(actor: str, thread_id: str) -> list[dict]:
    """Relit une session existante depuis le checkpointer (dernier checkpoint du thread dans Lakebase)."""
    return sm.transcript(thread_id)
