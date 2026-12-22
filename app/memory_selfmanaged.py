"""Mémoire de l'agent, en mode SELF-MANAGED : les classes Postgres standard de LangGraph, sur NOTRE projet Lakebase.

Ce qu'on utilise (bibliothèques open source LangGraph, aucun service de mémoire managé) :
  * mémoire court terme (la conversation)  : langgraph.checkpoint.postgres.PostgresSaver
        -> tables checkpoints, checkpoint_blobs, checkpoint_writes (1 thread LangGraph = 1 session)
  * mémoire long terme (les faits durables) : langgraph.store.postgres.PostgresStore + index pgvector
        -> table store (une valeur JSON par namespace/clé) et store_vectors (embeddings qwen3 1024 d, HNSW)
  Namespace = ("memories", <actor_id>), clé = sujet (profil, preferences, projets, achats).

Ce que ce choix apporte :
  * tout passe en SQL par notre pool psycopg : on voit et on peut requêter chaque ligne (jointures avec les
    données métier, analytique, branches Lakebase, PITR, rôles Postgres / RLS) ;
  * les outils mémoire (remember / recall_memory / forget / list_all_memories) sont écrits ici, sur le PostgresStore ;
  * la distillation (conversation -> faits durables) est notre propre code : distill(), un appel LLM ;
  * l'effacement RGPD est une transaction SQL : forget_actor().
En contrepartie, schéma, index, migrations et rétention sont à notre charge (quelques tables, voir l'explorateur).
"""
from __future__ import annotations

import json
import pathlib
import re
import threading
import time
from collections import defaultdict
from typing import Optional

from langchain_core.tools import BaseTool, tool
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.store.postgres import PostgresStore

import config
import platform_clients as pc
from memory_common import distill_prompt, lines_of, normalized, topic_slug

_saver: PostgresSaver | None = None
_store: PostgresStore | None = None
# Le modèle appelle souvent remember() plusieurs fois en parallèle : on sérialise la séquence
# lire / modifier / écrire par (client, sujet), sinon un fait pourrait en écraser un autre.
# (Verrou en mémoire du processus : suppose un seul worker uvicorn, ce qui est le cas de l'App.)
_locks: defaultdict = defaultdict(threading.Lock)
# Consignes de distillation (ce qu'il faut retenir ou non) : fichier texte modifiable sans toucher au code.
INSTRUCTIONS = (pathlib.Path(__file__).parent / "pipeline_instructions.md").read_text()


def saver() -> PostgresSaver:
    """Checkpointer LangGraph (mémoire court terme) sur le pool Lakebase, créé une seule fois.

    À chaque étape du graphe, LangGraph y écrit l'état de la conversation (messages, appels d'outils).
    Les tables sont créées une seule fois par scripts/setup_langgraph.py (le service principal de l'App
    n'a que des droits de lecture / écriture, pas de droits DDL).
    """
    global _saver
    if _saver is None:
        _saver = PostgresSaver(pc.pool())  # tables créées une fois par scripts/setup_langgraph.py
    return _saver


def store() -> PostgresStore:
    """Store LangGraph (mémoire long terme) avec index sémantique pgvector.

    index : chaque valeur écrite voit son champ « text » transformé en embedding (pc.embed, qwen3 1024 d)
    et rangé dans store_vectors ; search(query=...) fait alors une recherche par similarité cosinus
    (index HNSW de pgvector). Chaque écriture de fiche coûte donc un appel au modèle d'embeddings.
    """
    global _store
    if _store is None:
        _store = PostgresStore(pc.pool(), index={"dims": config.EMBED_DIMS, "embed": pc.embed, "fields": ["text"]})
    return _store


def ns(actor: str) -> tuple[str, str]:
    """Namespace des mémoires d'un client. En base, il devient le préfixe « memories.<actor_id> »."""
    return ("memories", actor)


def _put(actor: str, topic: str, lines: list[str], updated_by: str, session_id: str | None) -> None:
    """Écrit (ou supprime si vide) la fiche d'un sujet : un upsert dans store + son vecteur dans store_vectors.

    updated_by indique qui a écrit (« agent » pendant la conversation, « distillation » après coup) ;
    session_id garde la trace de la session d'origine.
    """
    if lines:
        store().put(ns(actor), topic, {"text": "\n".join(lines), "topic": topic, "updated_by": updated_by,
                                       "session_id": session_id})
    else:
        store().delete(ns(actor), topic)


def list_memories(actor: str) -> list[dict]:
    """Toutes les fiches d'un client (sans recherche), au format affiché par l'interface."""
    items = store().search(ns(actor), limit=100)
    return [{"path": f"/{i.key}.md", "content": i.value.get("text", ""), "updated_by": i.value.get("updated_by"),
             "session_id": i.value.get("session_id"),
             "updated_at": i.updated_at.isoformat() if i.updated_at else None,
             "created_at": i.created_at.isoformat() if i.created_at else None} for i in items]


def recall(actor: str, query: str, limit: int = 5) -> list[dict]:
    """Rappel en début de tour : les fiches les plus proches du message (recherche sémantique pgvector).

    Appelé par agent.run_turn avant chaque réponse : les faits trouvés sont injectés dans le prompt système,
    c'est ce qui permet à l'agent de « se souvenir » dans une nouvelle session.
    """
    items = store().search(ns(actor), query=query, limit=limit)
    return [{"path": f"/{i.key}.md", "content": i.value.get("text", ""),
             "score": round(i.score, 3) if i.score is not None else None} for i in items]


def memory_tools(actor: str, thread_id: str) -> list[BaseTool]:
    """Les quatre outils mémoire donnés à l'agent, écrits ici sur le PostgresStore.

    Sécurité : actor et thread_id sont capturés dans la closure ; le modèle ne peut donc ni choisir ni
    changer le client dont il lit ou écrit la mémoire (il ne voit que fact / topic / query).
    Chaque appel est une lecture / écriture SQL tracée (visible dans l'inspecteur).

    NB : les docstrings des outils restent en anglais : elles sont envoyées au modèle comme description.
    """

    # Ajoute un fait à la fiche d'un sujet (sans doublon), pendant la conversation.
    @tool
    def remember(fact: str, topic: str) -> str:
        """Persist a durable fact about the customer in long-term memory.

        Args:
            fact: one self-contained fact, e.g. "Shoe size 38".
            topic: one of profil, preferences, projets, achats.
        """
        fact = normalized(fact)
        if not fact:
            return "Nothing to remember."
        key = topic_slug(topic)
        with _locks[(actor, key)]:
            item = store().get(ns(actor), key)
            lines = lines_of(item.value.get("text", "")) if item else []
            if fact.casefold() not in {l.casefold() for l in lines}:
                lines.append(fact)
            _put(actor, key, lines, "agent", thread_id)
        return f"Remembered in /{key}.md."

    # Recherche sémantique dans la mémoire du client, à l'initiative du modèle.
    @tool
    def recall_memory(query: str) -> str:
        """Search the customer's long-term memory (semantic search with pgvector).

        Args:
            query: what to look for, in natural language.
        """
        res = recall(actor, query)
        return "\n".join(f"{r['path']} (score {r['score']}):\n{r['content']}" for r in res) or "No relevant memories."

    # Retire un fait (« oublie ma pointure ») : réécrit la fiche sans la ligne concernée.
    @tool
    def forget(fact: str, topic: str) -> str:
        """Remove a fact from long-term memory (customer request or fact no longer true).

        Args:
            fact: the fact to remove, as stored (or a close paraphrase).
            topic: the fact's topic (profil, preferences, projets, achats) or its path.
        """
        key = topic_slug(topic)
        with _locks[(actor, key)]:
            item = store().get(ns(actor), key)
            if not item:
                return f"No memory in /{key}.md."
            target = normalized(fact).casefold()
            lines = lines_of(item.value.get("text", ""))
            kept = [l for l in lines if l.casefold() != target and target not in l.casefold()]
            if len(kept) == len(lines):
                return f"Not found in /{key}.md:\n" + "\n".join(lines)
            _put(actor, key, kept, "agent", thread_id)
        return f"Forgot {len(lines) - len(kept)} fact(s) in /{key}.md."

    # Liste toutes les fiches du client.
    @tool
    def list_all_memories() -> str:
        """List what is stored in the customer's long-term memory (paths and facts)."""
        mem = list_memories(actor)
        return "\n".join(f"{m['path']}:\n{m['content']}" for m in mem) or "No memories yet."

    return [remember, recall_memory, forget, list_all_memories]


def transcript(thread_id: str) -> list[dict]:
    """Messages d'une session relus depuis le dernier checkpoint LangGraph (pas de table de messages à part).

    Le checkpoint EST l'historique : la distillation le relit directement, sans copie des messages.
    """
    tup = saver().get_tuple({"configurable": {"thread_id": thread_id}})
    return messages_from_checkpoint(tup)


def messages_from_checkpoint(tup) -> list[dict]:
    """Convertit l'état LangGraph (messages human / ai / tool) en liste simple {role, content} pour l'UI."""
    if not tup:
        return []
    out = []
    for m in tup.checkpoint.get("channel_values", {}).get("messages", []):
        role = {"human": "user", "ai": "assistant", "tool": "tool"}.get(getattr(m, "type", ""), None)
        text = m.content if isinstance(m.content, str) else " ".join(
            b.get("text", "") for b in m.content if isinstance(b, dict) and b.get("type") == "text")
        if role == "assistant" and getattr(m, "tool_calls", None):
            out.append({"role": "tool_call", "content": ", ".join(c["name"] for c in m.tool_calls)})
            if not text.strip():
                continue
        if role and text.strip():
            out.append({"role": role, "content": text if role != "tool" else text[:300]})
    return out


def distill(actor: str, thread_id: str, lang: str, llm) -> dict:
    """Distillation : transforme une session en faits durables et les fusionne dans la mémoire long terme.

    Étapes : 1) relire la conversation depuis le checkpoint ; 2) lire les fiches existantes du client ;
    3) un appel LLM fusionne les deux (prompt : memory_common.distill_prompt) ; 4) réécrire les fiches
    modifiées dans le store ; 5) journaliser l'exécution dans coach.distillations.
    Synchrone et à la demande (bouton « Distiller ») ; pourrait aussi être planifié dans un Job.
    """
    t0 = time.perf_counter()
    msgs = [m for m in transcript(thread_id) if m["role"] in ("user", "assistant")]
    if not msgs:
        return {"status": "empty", "facts": {}}
    convo = "\n".join(f"{m['role'].upper()}: {m['content']}" for m in msgs)
    existing = {m["path"].strip("/").removesuffix(".md"): lines_of(m["content"]) for m in list_memories(actor)}
    raw = llm.invoke(distill_prompt(lang, convo, existing, INSTRUCTIONS)).content
    # Les modèles « à raisonnement » renvoient une liste de blocs (raisonnement, puis texte) : on ne garde que le texte.
    raw = raw if isinstance(raw, str) else "".join(
        b.get("text", "") for b in raw if isinstance(b, dict) and b.get("type") == "text")
    # On extrait l'objet JSON même si le modèle ajoute une phrase ou une clôture markdown autour.
    found = re.search(r"\{.*\}", raw, re.S)
    if not found:
        raise ValueError("la distillation n'a pas renvoyé de JSON (réponse vide ou tronquée) : " + raw[:120])
    facts: dict = json.loads(found.group(0))
    changed = {}
    for topic, lines in facts.items():
        key = topic_slug(topic)
        if key not in config.TOPICS or not isinstance(lines, list):  # on ignore tout sujet inconnu
            continue
        _put(actor, key, [normalized(l) for l in lines if normalized(str(l))], "distillation", thread_id)
        changed[key] = lines
    ms = int((time.perf_counter() - t0) * 1000)
    pc.query("INSERT INTO coach.distillations (actor_id, thread_id, model, facts, duration_ms) VALUES (%s,%s,%s,%s,%s)",
             (actor, thread_id, config.DISTILL_MODEL, json.dumps(changed, ensure_ascii=False), ms))
    return {"status": "done", "facts": changed, "ms": ms}


def forget_actor(actor: str) -> dict:
    """Effacement RGPD d'un client sur NOTRE base : du SQL simple, dans UNE transaction.

    Supprime ses sessions (les trois tables de checkpoints), sa mémoire long terme (store + store_vectors)
    et les traces de la démo, puis écrit une ligne d'audit sans contenu personnel. Tout ou rien.
    Attention : la fenêtre de PITR de Lakebase conserve l'historique jusqu'à son expiration.
    """
    prefix = ".".join(ns(actor))
    with pc.pool().connection() as conn:
        with conn.transaction(), conn.cursor() as cur:
            # Les sessions (threads) du client, retrouvées via le journal des tours de la démo.
            cur.execute("SELECT DISTINCT thread_id FROM coach.turns WHERE backend = 'selfmanaged' AND actor_id = %s",
                        (actor,))
            threads = [r["thread_id"] for r in cur.fetchall()]
            counts = {}
            # Mémoire court terme : les trois tables de checkpoints de ces sessions.
            for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                cur.execute(f"DELETE FROM langgraph.{table} WHERE thread_id = ANY(%s)", (threads,))
                counts[table] = cur.rowcount
            # Mémoire long terme : vecteurs puis fiches du namespace du client.
            cur.execute("DELETE FROM langgraph.store_vectors WHERE prefix = %s", (prefix,))
            counts["store_vectors"] = cur.rowcount
            cur.execute("DELETE FROM langgraph.store WHERE prefix = %s", (prefix,))
            counts["store"] = cur.rowcount
            # Données propres à la démo (journal des distillations et des tours).
            cur.execute("DELETE FROM coach.distillations WHERE actor_id = %s", (actor,))
            counts["coach.distillations"] = cur.rowcount
            cur.execute("DELETE FROM coach.turns WHERE backend = 'selfmanaged' AND actor_id = %s", (actor,))
            counts["coach.turns"] = cur.rowcount
            # Preuve de l'effacement : uniquement des compteurs, aucun contenu personnel.
            cur.execute("INSERT INTO coach.audit (backend, actor_id, action, details) VALUES ('selfmanaged', %s, "
                        "'gdpr_erasure', %s)", (actor, json.dumps({"threads": len(threads), "rows": counts})))
    return {"threads": len(threads), "deleted_rows": counts}


def thread_stats(thread_id: Optional[str], actor: str) -> dict:
    """Compteurs affichés par l'inspecteur après chaque tour (lignes de checkpoints, fiches, vecteurs)."""
    rows = pc.query_untraced("""
        SELECT (SELECT count(*) FROM langgraph.checkpoints WHERE thread_id = %(t)s)       AS checkpoints,
               (SELECT count(*) FROM langgraph.checkpoint_blobs WHERE thread_id = %(t)s)  AS checkpoint_blobs,
               (SELECT count(*) FROM langgraph.checkpoint_writes WHERE thread_id = %(t)s) AS checkpoint_writes,
               (SELECT count(*) FROM langgraph.store WHERE prefix = %(p)s)                AS memory_items,
               (SELECT count(*) FROM langgraph.store_vectors WHERE prefix = %(p)s)        AS memory_vectors""",
                             {"t": thread_id or "", "p": ".".join(ns(actor))})
    return rows[0] if rows else {}
