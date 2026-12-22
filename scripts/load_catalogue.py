"""Charge le catalogue fictif (577 produits FR / EN + embeddings qwen3 pré-calculés) et des magasins / stocks synthétiques.

Les embeddings sont pré-calculés (data/products_emb.jsonl) : le chargement ne consomme donc aucun
appel au modèle, ce qui ménage le quota quotidien de Free Edition. Ré-exécutable : le catalogue est vidé puis rechargé.
"""
import json, pathlib, random, sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from common import connect

DATA = pathlib.Path(__file__).parents[1] / "data"  # données du paquet : products.jsonl + products_emb.jsonl
STORES = [  # magasins fictifs (villes réelles, adresses inventées pour la démo)
    ("annecy", "Annecy", "Magasin Annecy (démo)", "12 avenue des Alpes, 74000 Annecy"),
    ("brest", "Brest", "Magasin Brest (démo)", "5 rue de l'Iroise, 29200 Brest"),
    ("lyon", "Lyon", "Magasin Lyon Part-Dieu (démo)", "40 rue du Rhône, 69003 Lyon"),
    ("paris", "Paris", "Magasin Paris Madeleine (démo)", "8 boulevard de la Course, 75008 Paris"),
    ("lille", "Lille", "Magasin Villeneuve-d'Ascq (démo)", "1 allée du Sport, 59650 Villeneuve-d'Ascq"),
    ("marseille", "Marseille", "Magasin Marseille (démo)", "21 quai du Large, 13002 Marseille"),
    ("bordeaux", "Bordeaux", "Magasin Bordeaux (démo)", "3 cours de la Glisse, 33000 Bordeaux"),
    ("toulouse", "Toulouse", "Magasin Toulouse (démo)", "17 rue de l'Ovalie, 31000 Toulouse"),
]

prods = [json.loads(l) for l in open(DATA / "products.jsonl")]
embs = {e["sku"]: e for e in map(json.loads, open(DATA / "products_emb.jsonl"))}
vec = lambda v: "[" + ",".join(f"{x:.6f}" for x in v) + "]"

with connect() as conn, conn.cursor() as cur:
    cur.execute("TRUNCATE catalogue.stock, catalogue.stores, catalogue.products")
    # COPY : chargement en masse, beaucoup plus rapide que des INSERT ligne à ligne.
    with cur.copy("COPY catalogue.products (sku, brand, sport_fr, sport_en, category_fr, category_en, name_fr, name_en,"
                  " description_fr, description_en, gender, level, price_eur, rating, review_count, attributes,"
                  " tags_fr, tags_en, emb_fr, emb_en) FROM STDIN") as cp:
        for p in prods:
            e = embs[p["sku"]]
            cp.write_row([p["sku"], p["brand"], p["sport_fr"], p["sport_en"], p["category_fr"], p["category_en"],
                          p["name_fr"], p["name_en"], p["description_fr"], p["description_en"], p["gender"],
                          p["level"], p["price_eur"], p["rating"], p["review_count"],
                          json.dumps(p.get("attributes") or {}, ensure_ascii=False),
                          p.get("tags_fr") or [], p.get("tags_en") or [], vec(e["emb_fr"]), vec(e["emb_en"])])
    cur.executemany("INSERT INTO catalogue.stores VALUES (%s,%s,%s,%s)", STORES)
    rnd = random.Random(42)  # stock pseudo-aléatoire mais reproductible : ~18 % de ruptures, ~27 % de stock faible
    rows = []
    for p in prods:
        for s in STORES:
            r = rnd.random()
            rows.append((p["sku"], s[0], 0 if r < 0.18 else (rnd.randint(1, 3) if r < 0.45 else rnd.randint(4, 40))))
    cur.executemany("INSERT INTO catalogue.stock (sku, store_id, quantity) VALUES (%s,%s,%s)", rows)
    cur.execute("ANALYZE catalogue.products; ANALYZE catalogue.stock")
    cur.execute("SELECT (SELECT count(*) FROM catalogue.products), (SELECT count(*) FROM catalogue.stores),"
                " (SELECT count(*) FROM catalogue.stock)")
    print("products, stores, stock rows:", cur.fetchone())
