"""Trace d'un tour de conversation : chaque requête SQL, appel REST, appel LLM et appel d'outil.

C'est cette trace qui alimente l'« inspecteur » de l'interface : pour chaque message, elle montre exactement ce
que l'agent lit et écrit dans Lakebase (requêtes SQL générées par LangGraph), ses appels au modèle et aux outils.

La trace est rangée dans une ContextVar : deux tours exécutés en parallèle (deux utilisateurs de l'App)
ont chacun leur propre trace et ne se mélangent jamais.
"""
from __future__ import annotations

import contextvars
import json
import re
import time
from typing import Any

# Trace du tour en cours (None en dehors d'un tour : les appels ne sont alors pas tracés).
_current: contextvars.ContextVar["Trace | None"] = contextvars.ContextVar("trace", default=None)


class Trace:
    """Liste chronologique des événements d'un tour (horodatés en ms depuis le début du tour)."""

    def __init__(self, label: str = "") -> None:
        self.label = label
        self.t0 = time.perf_counter()
        self.events: list[dict[str, Any]] = []

    def add(self, kind: str, **kw: Any) -> None:
        """Ajoute un événement (kind = sql, rest, embedding, llm, tool_start, tool_end, step...)."""
        kw["kind"] = kind
        kw.setdefault("t_ms", round((time.perf_counter() - self.t0) * 1000, 1))
        self.events.append(kw)

    def elapsed_ms(self) -> int:
        """Durée écoulée depuis le début du tour."""
        return int((time.perf_counter() - self.t0) * 1000)


def start(label: str = "") -> tuple[Trace, contextvars.Token]:
    """Ouvre une trace pour le tour courant ; le jeton renvoyé permet de la refermer avec stop()."""
    t = Trace(label)
    return t, _current.set(t)


def stop(token: contextvars.Token) -> None:
    """Referme la trace ouverte par start()."""
    _current.reset(token)


def current() -> Trace | None:
    """Trace du tour en cours (lue par le curseur SQL et le client REST instrumentés)."""
    return _current.get()


def summarize(value: Any, depth: int = 0) -> Any:
    """Version compacte et sérialisable en JSON des paramètres SQL et des corps REST.

    Les vecteurs (embeddings de 1024 nombres) et les blobs binaires des checkpoints sont remplacés
    par un résumé (« <vector 1024 d> », « <bytea 3 456 B> ») pour garder l'inspecteur lisible.
    """
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<bytea {len(value):,} B>"
    if isinstance(value, str):
        if value.startswith("[") and value.count(",") > 50:
            return f"<vector {value.count(',') + 1} d>"
        return value if len(value) <= 160 else value[:157] + "..."
    if isinstance(value, (list, tuple)):
        if len(value) > 50 and all(isinstance(x, (int, float)) for x in value[:5]):
            return f"<vector {len(value)} d>"
        if depth > 2:
            return f"<{len(value)} items>"
        out = [summarize(v, depth + 1) for v in value[:8]]
        if len(value) > 8:
            out.append(f"... +{len(value) - 8}")
        return out
    if isinstance(value, dict):
        if depth > 2:
            return f"<{len(value)} keys>"
        return {str(k): summarize(v, depth + 1) for k, v in list(value.items())[:12]}
    try:
        return summarize(json.loads(json.dumps(value, default=str)), depth)
    except Exception:  # noqa: BLE001
        return str(value)[:160]


_WS = re.compile(r"\s+")


def clean_sql(text: str) -> str:
    """Texte SQL sur une seule ligne (espaces normalisés), tronqué pour l'affichage."""
    return _WS.sub(" ", text).strip()[:3000]
