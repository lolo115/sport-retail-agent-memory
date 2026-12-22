// Contenu de l'onglet « Architecture » et de l'onglet « Sécurité & RGPD » (version self-managed) :
//   * le schéma SVG de l'architecture, dessiné à la main (980 x 520) ; le modèle affiché vient de /api/config ;
//   * le tableau « les briques de la mémoire » (ce que c'est, où ça vit, comment c'est utilisé) ;
//   * les limites de Databricks Free Edition et la façon dont l'application s'y adapte ;
//   * l'extrait de code essentiel de la mémoire, l'exemple RLS et le contenu sécurité.
(function () {
  // Couleurs : B = mémoire / App, G = Lakebase « à vous », O = modèles, GR = éléments neutres.
  const B = "#0F6B5C", G = "#00A86B", O = "#FF8A00", GR = "#5B5B6B";

  // Boîte avec un titre et des lignes de sous-titre (séparées par \n), centrées.
  function box(x, y, w, h, title, sub, color, fill) {
    const lines = (sub || "").split("\n");
    return `<g><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="10" fill="${fill || "#fff"}" stroke="${color}" stroke-width="2"/>
      <text x="${x + w / 2}" y="${y + 24}" text-anchor="middle" class="svg-t" fill="${color}">${title}</text>
      ${lines.map((l, i) => `<text x="${x + w / 2}" y="${y + 44 + i * 16}" text-anchor="middle" class="svg-s">${l}</text>`).join("")}</g>`;
  }
  // Flèche (pleine ou pointillée) avec un libellé optionnel.
  function arrow(x1, y1, x2, y2, label, color, dashed, lx, ly) {
    const c = color || GR;
    return `<g><line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${c}" stroke-width="2" ${dashed ? 'stroke-dasharray="6 4"' : ""} marker-end="url(#ah)"/>
      ${label ? `<text x="${lx ?? (x1 + x2) / 2 + 6}" y="${ly ?? (y1 + y2) / 2 - 6}" class="svg-l" fill="${c}">${label}</text>` : ""}</g>`;
  }
  const defs = `<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="${GR}"/></marker></defs>`;

  // Schéma d'architecture. cfg = réponse de /api/config (modèle, projet Lakebase, base).
  //   ligne du haut : client -> Databricks App (agent LangGraph) -> modèles (chat + embeddings) ;
  //   cadre vert   : VOTRE projet Lakebase, accédé en SQL standard (mémoire court / long terme, données métier).
  window.diagram = function (L, cfg) {
    const fr = L === "fr";
    const gateway = cfg.llm.api === "gateway";
    const project = cfg.lakebase.project, db = cfg.lakebase.database;
    // Nom court d'un endpoint pour le schéma : « databricks-qwen35-122b-a10b » -> « qwen35-122b ».
    const short = (n) => (n || "").replace("databricks-", "").replace(/-a\d+b(-instruct)?$/, "");
    return `<svg viewBox="0 0 980 520" class="diagram">${defs}
      ${box(20, 30, 200, 70, fr ? "Client de l'enseigne" : "Retail customer", fr ? "web / appli magasin" : "web / store app", GR)}
      ${box(300, 20, 330, 100, "Databricks App", fr ? "Agent LangGraph « Coach Sport »\nPostgresSaver + PostgresStore\n(psycopg, jeton OAuth renouvelé)" : "LangGraph agent \"Sport Coach\"\nPostgresSaver + PostgresStore\n(psycopg, rotating OAuth token)", B, "#EEF6F4")}
      ${box(720, 4, 240, 82, gateway ? "Unity AI Gateway" : "Model Serving", (fr ? "agent : " : "agent: ") + short(cfg.llm.model) + "\n" + (fr ? "distillation : " : "distillation: ") + short(cfg.llm.distill_model), O)}
      ${box(720, 96, 240, 48, "Model Serving", short(cfg.embedding), O)}
      ${arrow(220, 65, 298, 65, "", GR)}
      ${arrow(630, 45, 718, 40, "chat", O)}
      ${arrow(630, 104, 718, 118, "embed", O)}
      <rect x="20" y="170" width="940" height="330" rx="14" fill="#F7FBF8" stroke="${G}" stroke-width="2"/>
      <text x="40" y="198" class="svg-t" fill="${G}">${fr ? `Votre projet Lakebase « ${project} » (Postgres 17), base ${db}` : `Your Lakebase project "${project}" (Postgres 17), database ${db}`}</text>
      ${arrow(465, 120, 465, 168, fr ? "SQL standard" : "plain SQL", G)}
      ${box(40, 215, 280, 125, fr ? "Mémoire court terme" : "Short-term memory", "langgraph.checkpoints\nlanggraph.checkpoint_blobs\nlanggraph.checkpoint_writes\n" + (fr ? "1 thread = 1 session" : "1 thread = 1 session"), B)}
      ${box(340, 215, 300, 125, fr ? "Mémoire long terme" : "Long-term memory", "langgraph.store (JSONB)\nlanggraph.store_vectors\n(pgvector, HNSW cosine)\n" + (fr ? "namespace (memories, client)" : "namespace (memories, customer)"), B)}
      ${box(660, 215, 280, 125, fr ? "Données métier" : "Business data", "catalogue.products (577)\ncatalogue.stores / stock\n" + (fr ? "FTS + pgvector, jointures" : "FTS + pgvector, joins"), G)}
      ${box(40, 360, 440, 120, fr ? "Distillation (notre code)" : "Distillation (our code)", fr ? "1 appel LLM : session -> faits durables\nfusion dans store (journal coach.distillations)\nà la demande, ou planifiable en Job" : "1 LLM call: session -> durable facts\nmerged into store (log coach.distillations)\non demand, or scheduled as a Job", GR)}
      ${box(500, 360, 440, 120, fr ? "Ce que Lakebase apporte" : "What Lakebase adds", fr ? "branches (tests sur copie des mémoires), PITR\nrôles Postgres, RLS, audit, mise en veille auto\nlakehouse : Lakebase CDF, synced tables" : "branches (test on a copy of memories), PITR\nPostgres roles, RLS, audit, scale-to-zero\nlakehouse: Lakebase CDF, synced tables", GR)}
    </svg>`;
  };

  // Les briques de la mémoire : [brique, ce que c'est, où ça vit, comment c'est utilisé].
  window.BRICKS = {
    fr: [
      ["Brique", "Ce que c'est", "Où ça vit", "Comment c'est utilisé"],
      ["Mémoire court terme", "L'état de la session en cours : messages, appels d'outils, résultats", "langgraph.checkpoints, checkpoint_blobs, checkpoint_writes (PostgresSaver)", "Relue et réécrite par LangGraph à chaque étape du graphe ; clé = thread_id (une session)"],
      ["Mémoire long terme", "Les faits durables du client, rangés en fiches (profil, préférences, projets, achats)", "langgraph.store (JSONB) + store_vectors (pgvector, HNSW)", "Recherche sémantique en début de tour ; outils remember / recall_memory / forget / list_all_memories"],
      ["Rappel", "Les fiches les plus proches du message du client", "Requête pgvector sur store_vectors", "Injecté dans le prompt système : l'agent se souvient sans que le client répète"],
      ["Distillation", "Conversation -> faits durables, fusionnés avec l'existant", "Notre code (memory_selfmanaged.distill) + journal coach.distillations", "À la demande (bouton) ; planifiable dans un Job"],
      ["Données métier", "Catalogue, magasins, stocks", "Schéma catalogue, même projet Lakebase", "Outils search_products (pgvector + plein texte) et check_stock (jointure SQL)"],
      ["Journal et audit", "Trace de chaque tour, effacements RGPD", "Schéma coach (turns, distillations, audit)", "Mesures de l'onglet Architecture, preuve d'effacement sans contenu personnel"],
      ["Accès", "Qui peut lire / écrire la mémoire", "Rôles Postgres (le service principal de l'App = un rôle)", "GRANT par schéma ; RLS possible pour cloisonner par client"],
    ],
    en: [
      ["Building block", "What it is", "Where it lives", "How it is used"],
      ["Short-term memory", "The state of the current session: messages, tool calls, results", "langgraph.checkpoints, checkpoint_blobs, checkpoint_writes (PostgresSaver)", "Read and rewritten by LangGraph at every graph step; key = thread_id (one session)"],
      ["Long-term memory", "The customer's durable facts, grouped in records (profile, preferences, projects, purchases)", "langgraph.store (JSONB) + store_vectors (pgvector, HNSW)", "Semantic search at the start of the turn; tools remember / recall_memory / forget / list_all_memories"],
      ["Recall", "The records closest to the customer's message", "pgvector query on store_vectors", "Injected into the system prompt: the agent remembers without the customer repeating"],
      ["Distillation", "Conversation -> durable facts, merged with what exists", "Our code (memory_selfmanaged.distill) + log coach.distillations", "On demand (button); can be scheduled as a Job"],
      ["Business data", "Catalogue, stores, stock", "Schema catalogue, same Lakebase project", "Tools search_products (pgvector + full-text) and check_stock (SQL join)"],
      ["Log and audit", "Trace of every turn, GDPR erasures", "Schema coach (turns, distillations, audit)", "Architecture tab measurements, proof of erasure with no personal content"],
      ["Access", "Who can read / write memory", "Postgres roles (the App's service principal = one role)", "Per-schema GRANTs; RLS possible to isolate customers"],
    ],
  };

  // Limites de Databricks Free Edition (documentation publique, et valeurs observées sur le projet de la démo)
  // et adaptation de l'application. Affiché seulement si /api/config renvoie edition = « free ».
  window.FREE_LIMITS = {
    fr: [
      "Un seul projet Lakebase par compte : la mémoire, le catalogue et le journal partagent le même projet.",
      "Projet observé : branche limitée à 512 Mo et compute de 1 CU avec mise en veille ; cette démo n'utilise que quelques Mo, mais le premier appel après une mise en veille est plus lent.",
      "Choix de modèles limité et pas de model service Unity AI Gateway : l'agent et la distillation utilisent des endpoints Model Serving (route compatible OpenAI /serving-endpoints).",
      "3 Apps par compte, et une App s'arrête 24 h après son démarrage ou son redéploiement : la redémarrer avant une démo.",
      "Quota quotidien : s'il est dépassé, les ressources de calcul du workspace sont coupées jusqu'au lendemain.",
      "La mémoire managée de Databricks (Beta) n'est pas utilisée : son memory pipeline (distillation) n'est pas disponible sur Free Edition. Cette version est 100 % self-managed.",
    ],
    en: [
      "One Lakebase project per account: memory, catalogue and log share the same project.",
      "Observed project: branch limited to 512 MB and 1 CU compute with scale-to-zero; this demo uses only a few MB, but the first call after a suspend is slower.",
      "Limited choice of models and no Unity AI Gateway model service: the agent and distillation use Model Serving endpoints (OpenAI-compatible route /serving-endpoints).",
      "3 Apps per account, and an App stops 24 h after it starts or is redeployed: restart it before a demo.",
      "Daily quota: when exceeded, the workspace's compute resources are shut down until the next day.",
      "Databricks managed memory (Beta) is not used: its memory pipeline (distillation) isn't available on Free Edition. This version is 100% self-managed.",
    ],
  };

  // Extrait « le code de la mémoire » (fidèle à agent.py et memory_selfmanaged.py).
  window.CODE = (cfg) => `# Model: OpenAI-compatible route, Databricks OAuth on every call (no API key to manage)
llm = ChatOpenAI(model="${cfg.llm.model}", base_url=f"{host}${cfg.llm.api === "gateway" ? "/ai-gateway/mlflow/v1" : "/serving-endpoints"}",
                 api_key="databricks", http_client=httpx.Client(auth=DatabricksAuth()))

# Short-term memory: LangGraph checkpoints in our Lakebase project (psycopg pool, OAuth token per connection)
checkpointer = PostgresSaver(pool)

# Long-term memory: JSON records + pgvector index (qwen3 embeddings, 1024 d)
store = PostgresStore(pool, index={"dims": 1024, "embed": qwen3_embed, "fields": ["text"]})
memory = memory_tools(store, actor)              # remember / recall_memory / forget on ("memories", actor)

# One turn: recall -> agent (model <-> tools) -> new checkpoints
facts = store.search(("memories", actor), query=user_message, limit=5)
agent = create_agent(model=llm, tools=[search_products, check_stock, *memory],
                     checkpointer=checkpointer, system_prompt=prompt_with(facts))
agent.invoke({"messages": [HumanMessage(user_message)]}, {"configurable": {"thread_id": session_id}})`;

  // Exemple RLS (non activé dans la démo) : cloisonnement par client côté Postgres.
  window.RLS_SQL = `-- Example (not enabled in this demo): one customer per transaction
ALTER TABLE langgraph.store ENABLE ROW LEVEL SECURITY;
ALTER TABLE langgraph.store FORCE ROW LEVEL SECURITY;
CREATE POLICY per_customer ON langgraph.store
  USING (prefix = 'memories.' || current_setting('coach.actor_id', true));
-- the app sets the customer at the start of each transaction:
SELECT set_config('coach.actor_id', 'client-ines-lyon', true);

-- Read-only analyst role on the memory tables (Postgres native)
CREATE ROLE memory_analyst NOLOGIN;
GRANT USAGE ON SCHEMA langgraph TO memory_analyst;
GRANT SELECT ON langgraph.store TO memory_analyst;`;

  // Onglet sécurité : modèle de sécurité de la mémoire self-managed.
  window.SECURITY = {
    fr: ["Vos règles Postgres : l'App (service principal) n'a que USAGE + DML sur les schémas langgraph, coach, et SELECT sur catalogue ; les tables sont créées par le propriétaire du projet.",
         "actor_id sépare les mémoires des clients mais n'est pas un contrôle d'accès : l'application le dérive de l'identité du client, jamais d'un paramètre fourni par le modèle (ici, il est capturé dans la closure des outils).",
         "RLS possible pour cloisonner par client (exemple ci-dessous), rôles en lecture seule pour l'analytique, audit Lakebase.",
         "Pas de mot de passe stocké : chaque connexion utilise un jeton OAuth Lakebase, renouvelé automatiquement.",
         "Branches Lakebase : tester une nouvelle version de l'agent sur une copie des mémoires de production, sans les toucher.",
         "Effacement RGPD : quelques DELETE dans une transaction, plus une ligne dans coach.audit (sans contenu personnel).",
         "PITR : attention, l'historique Lakebase (fenêtre de restauration) conserve les données effacées jusqu'à expiration de la fenêtre."],
    en: ["Your Postgres rules: the App (service principal) only has USAGE + DML on schemas langgraph, coach, and SELECT on catalogue; tables are created by the project owner.",
         "actor_id separates customers' memories but is not access control: the app derives it from the customer's identity, never from a model-supplied argument (here it is captured in the tools' closure).",
         "RLS to isolate customers (example below), read-only roles for analytics, Lakebase audit.",
         "No stored password: every connection uses a Lakebase OAuth token, renewed automatically.",
         "Lakebase branches: test a new agent version against a copy of production memories without touching them.",
         "GDPR erasure: a few DELETEs in one transaction, plus a row in coach.audit (no personal content).",
         "PITR: note that Lakebase history (restore window) keeps erased data until the window expires."],
  };
})();
