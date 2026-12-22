-- Coach Sport (version self-managed) : schéma de la base agent_memory du projet Lakebase sport-retail-agent-memory.
-- Données fictives de démonstration uniquement. À exécuter une fois, par le propriétaire du projet.
--   langgraph : tables créées par LangGraph lui-même (scripts/setup_langgraph.py) :
--               PostgresSaver = mémoire court terme, PostgresStore = mémoire long terme ;
--   catalogue : données métier lues par les outils de l'agent (produits, magasins, stocks) ;
--   coach     : tenue de la démo (traces des tours pour l'inspecteur, distillations, journal d'audit RGPD).
-- Free Edition : une branche est limitée à 512 Mo ; ce schéma et ses données n'en utilisent que quelques Mo.
CREATE EXTENSION IF NOT EXISTS vector;    -- pgvector : embeddings et index HNSW
CREATE EXTENSION IF NOT EXISTS unaccent;  -- recherche plein texte insensible aux accents
CREATE SCHEMA IF NOT EXISTS langgraph;
CREATE SCHEMA IF NOT EXISTS catalogue;
CREATE SCHEMA IF NOT EXISTS coach;

-- Configuration plein texte française qui ignore les accents (« étanche » = « etanche »)
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_ts_config WHERE cfgname = 'fr_unaccent') THEN
    CREATE TEXT SEARCH CONFIGURATION catalogue.fr_unaccent (COPY = pg_catalog.french);
    ALTER TEXT SEARCH CONFIGURATION catalogue.fr_unaccent
      ALTER MAPPING FOR hword, hword_part, word WITH unaccent, french_stem;
  END IF;
END $$;

-- Catalogue produits (FR + EN), avec deux embeddings (qwen3, 1024 d) et deux tsvector générés pour la recherche hybride.
CREATE TABLE IF NOT EXISTS catalogue.products (
  sku            text PRIMARY KEY,
  brand          text NOT NULL,
  sport_fr       text NOT NULL,  sport_en       text NOT NULL,
  category_fr    text NOT NULL,  category_en    text NOT NULL,
  name_fr        text NOT NULL,  name_en        text NOT NULL,
  description_fr text NOT NULL,  description_en text NOT NULL,
  gender         text NOT NULL,  level          text NOT NULL,
  price_eur      numeric(8,2) NOT NULL,
  rating         numeric(2,1),   review_count   int,
  attributes     jsonb,
  tags_fr        text[],         tags_en        text[],
  emb_fr         vector(1024),   emb_en         vector(1024),
  tsv_fr tsvector GENERATED ALWAYS AS (
    setweight(to_tsvector('catalogue.fr_unaccent'::regconfig, name_fr), 'A') ||
    setweight(to_tsvector('catalogue.fr_unaccent'::regconfig, sport_fr || ' ' || category_fr), 'B') ||
    setweight(to_tsvector('catalogue.fr_unaccent'::regconfig, description_fr), 'C')) STORED,
  tsv_en tsvector GENERATED ALWAYS AS (
    setweight(to_tsvector('english'::regconfig, name_en), 'A') ||
    setweight(to_tsvector('english'::regconfig, sport_en || ' ' || category_en), 'B') ||
    setweight(to_tsvector('english'::regconfig, description_en), 'C')) STORED
);
-- Index HNSW (pgvector, distance cosinus) pour la partie sémantique, GIN pour la partie plein texte.
CREATE INDEX IF NOT EXISTS products_emb_fr_hnsw ON catalogue.products USING hnsw (emb_fr vector_cosine_ops);
CREATE INDEX IF NOT EXISTS products_emb_en_hnsw ON catalogue.products USING hnsw (emb_en vector_cosine_ops);
CREATE INDEX IF NOT EXISTS products_tsv_fr_gin  ON catalogue.products USING gin (tsv_fr);
CREATE INDEX IF NOT EXISTS products_tsv_en_gin  ON catalogue.products USING gin (tsv_en);

-- Magasins fictifs et stock par magasin (outil check_stock).
CREATE TABLE IF NOT EXISTS catalogue.stores (
  store_id  text PRIMARY KEY,
  city      text NOT NULL,
  name      text NOT NULL,
  address   text NOT NULL
);
CREATE TABLE IF NOT EXISTS catalogue.stock (
  sku        text REFERENCES catalogue.products(sku),
  store_id   text REFERENCES catalogue.stores(store_id),
  quantity   int NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (sku, store_id)
);

-- Une ligne par tour de conversation : liste des sessions, mesures de l'onglet Architecture, trace de l'inspecteur.
-- (La colonne backend vaut toujours 'selfmanaged' dans cette version ; elle est gardée pour rester compatible
--  avec la version de démonstration qui compare aussi la mémoire managée.)
CREATE TABLE IF NOT EXISTS coach.turns (
  turn_id     bigserial PRIMARY KEY,
  created_at  timestamptz NOT NULL DEFAULT now(),
  backend     text NOT NULL CHECK (backend IN ('managed','selfmanaged')),
  actor_id    text NOT NULL,
  thread_id   text NOT NULL,
  lang        text NOT NULL,
  user_msg    text NOT NULL,
  answer      text,
  latency_ms  int,
  trace       jsonb
);
CREATE INDEX IF NOT EXISTS turns_actor_idx ON coach.turns (backend, actor_id, thread_id, created_at);

-- Exécutions de la distillation (extraction par LLM des faits durables d'une session).
CREATE TABLE IF NOT EXISTS coach.distillations (
  run_id      bigserial PRIMARY KEY,
  created_at  timestamptz NOT NULL DEFAULT now(),
  actor_id    text NOT NULL,
  thread_id   text NOT NULL,
  model       text NOT NULL,
  facts       jsonb NOT NULL,
  duration_ms int
);

-- Journal d'audit RGPD : enregistre QU'UN effacement a eu lieu, jamais le contenu effacé.
CREATE TABLE IF NOT EXISTS coach.audit (
  audit_id   bigserial PRIMARY KEY,
  created_at timestamptz NOT NULL DEFAULT now(),
  backend    text NOT NULL,
  actor_id   text NOT NULL,
  action     text NOT NULL,
  details    jsonb
);
