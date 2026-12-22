"""Outils « métier » de l'agent : recherche dans le catalogue et stock par magasin.

  * search_products : recherche hybride dans le catalogue (sémantique pgvector + plein texte Postgres) ;
  * check_stock     : stock d'un produit par magasin.

Ils lisent le schéma « catalogue » du même projet Lakebase que la mémoire de l'agent : c'est l'intérêt de
Lakebase, les données métier et la mémoire vivent au même endroit et se joignent en SQL.
"""
from __future__ import annotations

import json
from typing import Optional

from langchain_core.tools import BaseTool, tool

import platform_clients as pc

# Configuration de recherche plein texte par langue (français sans accents, anglais).
FTS_CONFIG = {"fr": "catalogue.fr_unaccent", "en": "english"}

# Recherche hybride en UNE requête SQL : filtres métier (prix, genre), puis deux classements
# (proximité de vecteurs et pertinence plein texte), fusionnés par Reciprocal Rank Fusion (RRF).
SEARCH_SQL = """
WITH q AS (
  SELECT %(vec)s::vector AS v,
         replace(plainto_tsquery(%(cfg)s::regconfig, %(q)s)::text, '&', '|')::tsquery AS tq
), filtered AS (
  SELECT * FROM catalogue.products p
  WHERE (%(max_price)s::numeric IS NULL OR p.price_eur <= %(max_price)s::numeric)
    AND (%(gender)s::text IS NULL OR p.gender IN (%(gender)s::text, 'mixte'))
), sem AS (            -- semantic leg: pgvector cosine distance (HNSW index)
  SELECT sku, row_number() OVER (ORDER BY f.emb_{lang} <=> q.v) AS r
  FROM filtered f, q ORDER BY f.emb_{lang} <=> q.v LIMIT 30
), kw AS (             -- keyword leg: Postgres full-text search (GIN index)
  SELECT sku, row_number() OVER (ORDER BY ts_rank_cd(f.tsv_{lang}, q.tq) DESC) AS r
  FROM filtered f, q WHERE f.tsv_{lang} @@ q.tq
  ORDER BY ts_rank_cd(f.tsv_{lang}, q.tq) DESC LIMIT 30
), fused AS (          -- reciprocal rank fusion
  SELECT sku, sum(1.0 / (60 + r)) AS rrf FROM (SELECT * FROM sem UNION ALL SELECT * FROM kw) u GROUP BY sku
)
SELECT p.sku, p.brand, p.name_{lang} AS name, p.category_{lang} AS category, p.gender, p.level,
       p.price_eur, p.rating, left(p.description_{lang}, 260) AS description, round(f.rrf::numeric, 4) AS score
FROM fused f JOIN catalogue.products p USING (sku)
ORDER BY f.rrf DESC LIMIT %(k)s
"""

# Stock d'un SKU dans tous les magasins (ou dans une ville), avec une jointure produits / magasins.
STOCK_SQL = """
SELECT s.store_id, s.name AS store, s.city, st.quantity, p.name_{lang} AS product, p.price_eur
FROM catalogue.stock st
JOIN catalogue.stores s USING (store_id)
JOIN catalogue.products p USING (sku)
WHERE st.sku = %(sku)s AND (%(city)s::text IS NULL OR unaccent(lower(s.city)) = unaccent(lower(%(city)s::text)))
ORDER BY st.quantity DESC
"""


def catalogue_tools(lang: str) -> list[BaseTool]:
    """Construit les deux outils catalogue pour une langue (noms et descriptions de produits FR ou EN)."""
    lang = "en" if lang == "en" else "fr"

    # NB : les docstrings des outils restent en anglais : LangChain les envoie au modèle comme description
    # de l'outil et de ses arguments. Les modifier changerait le comportement de l'agent.

    # Outil 1 : recherche produits. Calcule l'embedding de la demande, puis exécute SEARCH_SQL.
    @tool
    def search_products(query: str, max_price: Optional[float] = None, gender: Optional[str] = None,
                        limit: int = 5) -> str:
        """Search the retailer's catalogue (hybrid semantic + keyword search).

        Args:
            query: what the customer needs, in natural language (e.g. "trail shoes for technical descents").
            max_price: optional maximum price in euros.
            gender: optional "homme", "femme" or "enfant" (unisex products are always included).
            limit: number of products to return (1-8).
        """
        g = gender if gender in ("homme", "femme", "enfant") else None
        vec = pc.embed([query])[0]
        rows = pc.query(SEARCH_SQL.format(lang=lang),
                        {"vec": pc.vec_literal(vec), "q": query, "cfg": FTS_CONFIG[lang],
                         "max_price": max_price, "gender": g, "k": max(1, min(int(limit), 8))})
        for r in rows:
            r["price_eur"] = float(r["price_eur"])
            r["rating"] = float(r["rating"]) if r["rating"] is not None else None
            r["score"] = float(r["score"])
        return json.dumps(rows, ensure_ascii=False)

    # Outil 2 : stock par magasin, à partir du SKU renvoyé par search_products.
    @tool
    def check_stock(sku: str, city: Optional[str] = None) -> str:
        """Check the stock of a product (by SKU, e.g. SR-8001234) in the retailer's stores, optionally in one city.

        Args:
            sku: product SKU returned by search_products.
            city: optional city of the store (Annecy, Brest, Lyon, Paris, Lille, Marseille, Bordeaux, Toulouse).
        """
        rows = pc.query(STOCK_SQL.format(lang=lang), {"sku": sku.strip().upper(), "city": city})
        for r in rows:
            r["price_eur"] = float(r["price_eur"])
        return json.dumps(rows or [{"info": "no stock information for this SKU / city"}], ensure_ascii=False)

    return [search_products, check_stock]
