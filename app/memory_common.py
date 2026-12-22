"""Fonctions utilitaires de la mémoire long terme : nommage des sujets, normalisation des faits, prompt de distillation.

La mémoire long terme est rangée en « fiches » : une par sujet et par client (profil, préférences, projets,
achats), contenant des faits courts, un par ligne. Ces fonctions garantissent un format stable, que les faits
soient écrits par l'agent pendant la conversation (outil remember) ou par la distillation après coup.
"""
import re
import unicodedata

import config

_NON_SLUG = re.compile(r"[^a-z0-9_-]+")


def topic_slug(topic: str) -> str:
    """Normalise le nom d'un sujet en clé stable : « Préférences » -> « preferences ».

    Le modèle peut écrire « Préférences », « preferences » ou « /preferences.md » : tout aboutit à la même fiche.
    Accepte aussi un chemin tel qu'affiché par list/recall : « /profil.md ».
    """
    t = (topic or "").strip().lstrip("/")
    if t.lower().endswith(".md"):  # « /profil.md » -> « profil »
        t = t[:-3]
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    t = _NON_SLUG.sub("-", t).strip("-_")
    return t[:64] or "profil"


def normalized(text: str) -> str:
    """Un fait = une ligne propre : espaces normalisés, sans tiret de liste en tête."""
    return " ".join((text or "").replace("\n", " ").split()).lstrip("- ").strip()


def lines_of(text: str) -> list[str]:
    """Découpe le contenu d'une fiche en liste de faits (une ligne non vide = un fait)."""
    return [normalized(l) for l in (text or "").splitlines() if normalized(l)]


def distill_prompt(lang: str, transcript: str, existing: dict[str, list[str]], instructions: str) -> str:
    """Prompt de la distillation (utilisé par memory_selfmanaged.distill).

    La distillation transforme une conversation en faits durables. Le LLM reçoit :
      * les consignes (pipeline_instructions.md : ce qu'il faut retenir, ce qu'il ne faut jamais stocker) ;
      * les fiches existantes du client ;
      * la nouvelle conversation ;
    et renvoie en JSON la liste COMPLÈTE et fusionnée des faits de chaque sujet modifié
    (doublons retirés, faits contredits remplacés, faits que le client a demandé d'oublier supprimés).

    """
    ex = "\n".join(f"/{k}.md:\n" + "\n".join(f"- {l}" for l in v) for k, v in existing.items()) or "(none)"
    return (f"{instructions}\n\nEXISTING MEMORIES OF THIS CUSTOMER:\n{ex}\n\nNEW CONVERSATION:\n{transcript}\n\n"
            "Return ONLY a JSON object whose keys are among " + ", ".join(config.TOPICS) +
            " and whose values are the COMPLETE updated list of facts for that topic (merge existing and new facts,"
            " remove duplicates, replace contradicted facts, drop facts the customer asked to forget). Use an empty"
            " list to delete a topic. Omit topics that do not change. No markdown fence.")
