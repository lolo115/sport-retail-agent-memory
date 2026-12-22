"""Configuration statique de la démo « Coach Sport », version self-managed (données fictives).

Cette version n'a qu'un seul backend mémoire : les classes Postgres standard de LangGraph, sur VOTRE projet
Lakebase. Elle est pensée pour fonctionner sur Databricks Free Edition (voir README.md, « Limites Free Edition »).

Les valeurs « infrastructure » peuvent être surchargées par des variables d'environnement (définies dans
app.yaml une fois l'App déployée) ; les valeurs par défaut correspondent au workspace Free Edition de la démo
et servent aussi au lancement en local.
"""
import os

APP_TITLE = "Coach Sport - mémoire d'agent self-managed sur Lakebase"

# Édition du workspace : « free » affiche un bandeau et les limites de Free Edition dans l'interface.
WORKSPACE_EDITION = os.getenv("WORKSPACE_EDITION", "free")

# ------------------------------------------------------------------ Lakebase (le seul backend)
# Notre projet Lakebase héberge tout : les tables LangGraph (mémoire court et long terme), le catalogue
# produits / stocks utilisé par les outils de l'agent, et le schéma « coach » (journal des tours, audit RGPD).
# Free Edition : un seul projet Lakebase par compte, 512 Mo par branche, compute de 1 CU avec mise en veille.
LB_ENDPOINT = os.getenv("LB_ENDPOINT", "projects/sport-retail-agent-memory/branches/production/endpoints/primary")
LB_PROJECT = LB_ENDPOINT.split("/")[1]
PG_DATABASE = os.getenv("PG_DATABASE", "agent_memory")

# ------------------------------------------------------------------ modèles
# Free Edition n'expose pas les model services de Unity AI Gateway (ni tous les modèles) : on appelle directement un endpoint
# Foundation Model API de Model Serving, via sa route compatible OpenAI (/serving-endpoints/chat/completions).
#   LLM_API = « serving » : endpoint Model Serving (Free Edition) ;
#   LLM_API = « gateway » : model service Unity AI Gateway (/ai-gateway/mlflow/v1), sur un workspace standard.
LLM_API = os.getenv("LLM_API", "serving")
# Choix du modèle (comparatif sur le premier tour d'Inès, 2 essais chacun, 22/12/2026) : Qwen3.5 122B appelle bien
# remember + search_products et n'invente aucun produit (5-7 s) ; gpt-oss 120b est correct mais lent (70-130 s) ;
# Qwen3-Next 80B saute des appels d'outils et invente des produits. Les modèles Llama de Free Edition sont dépréciés.
LLM_MODEL = os.getenv("LLM_MODEL", "databricks-qwen35-122b-a10b")
LLM_LABEL = os.getenv("LLM_LABEL", "Qwen3.5 122B (Model Serving)")  # libellé affiché dans l'interface
# Modèle de la DISTILLATION (conversation -> JSON de faits). Qwen3.5 est un modèle « à raisonnement » qui ne se
# désactive pas sur cet endpoint : sur une distillation il consomme ~3 000 jetons de raisonnement (20 s) et peut ne
# rien rendre. L'extraction en JSON n'appelle aucun outil : un modèle sans raisonnement suffit et répond en ~1 s.
DISTILL_MODEL = os.getenv("DISTILL_MODEL", "databricks-qwen3-next-80b-a3b-instruct")
LLM_ROUTE = "/ai-gateway/mlflow/v1/chat/completions" if LLM_API == "gateway" else "/serving-endpoints/chat/completions"
EMBED_ENDPOINT = os.getenv("EMBED_ENDPOINT", "databricks-qwen3-embedding-0-6b")  # 1024 dimensions, multilingue
EMBED_DIMS = 1024

# Sujets (« fiches ») de la mémoire long terme : une entrée par sujet et par client, clé du PostgresStore.
TOPICS = ("profil", "preferences", "projets", "achats")

# Clients fictifs de la démo. actor_id = identifiant du client : il sépare les mémoires des clients
# (namespace ("memories", actor_id) du PostgresStore).
# seeded=True : historique pré-rempli par scripts/seed_personas.py ; Inès reste vierge pour la démo en direct.
PERSONAS = [
    {
        "id": "client-camille-annecy", "name": "Camille Martin", "initials": "CM", "city": "Annecy",
        "store": "annecy", "color": "#0F6B5C",
        "pitch": {"fr": "Traileuse à Annecy, prépare un trail de 40 km au printemps.",
                  "en": "Trail runner in Annecy, preparing a 40 km trail race in spring."},
        "seeded": True,
        "prompts": {
            "fr": ["Bonjour, je cours du trail autour d'Annecy et je prépare un 40 km en avril. Je chausse du 39 et je préfère un drop faible.",
                   "Quelles chaussures me conseilles-tu pour les descentes techniques ?",
                   "Elles sont dispo dans mon magasin ?"],
            "en": ["Hi, I run trails around Annecy and I'm preparing a 40 km race in April. I'm a size 39 and I prefer a low drop.",
                   "Which shoes would you recommend for technical descents?",
                   "Are they available in my store?"]},
    },
    {
        "id": "client-famille-legoff-brest", "name": "Famille Le Goff", "initials": "LG", "city": "Brest",
        "store": "brest", "color": "#2C7DA0",
        "pitch": {"fr": "Famille débutante en randonnée (enfants de 8 et 11 ans), météo bretonne.",
                  "en": "Beginner hiking family (kids aged 8 and 11), Breton weather."},
        "seeded": True,
        "prompts": {
            "fr": ["Bonjour, nous débutons la randonnée en famille près de Brest avec nos enfants de 8 et 11 ans. Il pleut souvent, et le budget est serré.",
                   "Il nous faut des vestes de pluie pour les enfants.",
                   "Et pour nous deux, un sac à dos de journée ?"],
            "en": ["Hello, we're starting family hiking near Brest with our kids aged 8 and 11. It rains a lot, and our budget is tight.",
                   "We need rain jackets for the kids.",
                   "And a day backpack for the two of us?"]},
    },
    {
        "id": "client-ines-lyon", "name": "Inès Benali", "initials": "IB", "city": "Lyon",
        "store": "lyon", "color": "#E3262F",
        "pitch": {"fr": "Débute le padel à Lyon. Profil vierge : idéal pour la démo en direct.",
                  "en": "Just started padel in Lyon. Empty profile: use it for the live demo."},
        "seeded": False,
        "prompts": {
            "fr": ["Bonjour ! Je viens de commencer le padel, je joue deux fois par semaine à Lyon. Je chausse du 38 et mon budget raquette est d'environ 80 €.",
                   "Tu peux vérifier si elle est disponible dans mon magasin ?",
                   "Il me faudrait aussi des chaussures pour mes matchs.",
                   "Oublie ma pointure, s'il te plaît."],
            "en": ["Hi! I've just started padel, I play twice a week in Lyon. I'm a size 38 and my racket budget is around 80 euros.",
                   "Can you check whether it's available in my store?",
                   "I'd also need shoes for my matches.",
                   "Please forget my shoe size."]},
    },
]
PERSONA_BY_ID = {p["id"]: p for p in PERSONAS}
