# Coach Sport: an AI agent that remembers, built on Lakebase (Databricks Free Edition)

*[Version française : README.fr.md](README.fr.md)*

Coach Sport is a small demo application: a conversational assistant for a **fictitious sporting goods retailer**.
It advises customers, searches a product catalogue, checks store stock and, most importantly, **remembers each
customer from one conversation to the next** (shoe size, sport, budget, goals...).

All of that memory is stored in ordinary database tables, in **Lakebase**, the Postgres database built into Databricks.
The app runs on the free version of Databricks (**Free Edition**), with no credit card.

All data is fictitious: 577 generated products, 8 invented stores, 3 invented customers.

---

## 1. Key concepts in two minutes

| Term | What it means here |
|---|---|
| **Databricks workspace** | Your Databricks space, reached through a URL such as `https://dbc-xxxx.cloud.databricks.com`. Everything below lives in it. |
| **Free Edition** | The free, personal version of Databricks. It has daily usage limits (see section 4). |
| **Lakebase** | A **PostgreSQL** database managed by Databricks. There is no server to install, it scales automatically, and it goes to sleep when unused. It's organised as a **project**, which contains **branches** (independent copies of the data), and each branch runs on a **compute**, the Postgres server that executes queries. |
| **Databricks App** | A web application hosted by Databricks. It runs under its own identity, a **service principal**, which is given only the permissions it needs. |
| **Model Serving** | The Databricks service that exposes AI models through an API. This app uses three of them: one to converse, one to summarise, one to compute embeddings. |
| **LangGraph** | An open-source Python library for building AI agents. It provides ready-made classes to store an agent's memory in Postgres. |
| **Short-term memory** | The current conversation: messages, tool calls, results. LangGraph saves it as **checkpoints**, one per step. |
| **Long-term memory** | What the agent remembers about a customer across sessions, stored as short records: profile, preferences, projects, purchases. |
| **Embedding** | A list of 1,024 numbers that captures the meaning of a text. Two texts with similar meanings get similar embeddings: that's how the agent finds "size 38" when the customer asks for "shoes". The **pgvector** extension stores and searches these vectors in Postgres. |
| **Distillation** | After a conversation, an AI model rereads it and keeps only the durable facts, merged into the customer's records. |

---

## 2. How the app is built

```
   Browser (customer / presenter)
          │
          ▼
 ┌─────────────────────────── Databricks App "sport-retail-agent-memory" ───────────────────────────┐
 │  Web interface (HTML + JavaScript)  ──►  FastAPI API (Python)  ──►  LangGraph agent "Coach Sport"  │
 └───────────────────────────────┬─────────────────────────────────────────────┬────────────────────┘
                                 │ SQL (Postgres)                              │ HTTPS
                                 ▼                                             ▼
 ┌──────────── Lakebase project "sport-retail-agent-memory", database agent_memory ───┐   ┌──── Model Serving ────┐
 │ schema langgraph : checkpoints (short-term memory), store + vectors (long-term)    │   │ agent: Qwen3.5 122B   │
 │ schema catalogue : products, stores, stock (business data)                         │   │ summary: Qwen3-Next   │
 │ schema coach     : log of each turn, distillations, GDPR audit                     │   │ embeddings: qwen3     │
 └────────────────────────────────────────────────────────────────────────────────────┘   └───────────────────────┘
```

**What happens when a customer sends a message**

1. **Recall.** The app computes the embedding of the message and searches the customer's long-term memory for the
   closest records (a pgvector query). The facts it finds are added to the agent's instructions.
2. **Agent.** The AI model reads the conversation (LangGraph reloads it from the checkpoints) and decides which tools
   to call:
   - `search_products`: search the catalogue, meaning plus keywords, in a single SQL query;
   - `check_stock`: stock of a product in a store;
   - `remember`, `recall_memory`, `forget`, `list_all_memories`: read and write the customer's memory.
3. **Save.** LangGraph writes the new state of the conversation (checkpoints). Facts memorised with `remember` go into
   the `store` table and their embedding into `store_vectors`.
4. **Trace.** The app logs every SQL query, model call and tool call. The interface's **inspector** shows them, so you
   can see exactly what the agent reads and writes.

The **"Distill the session"** button runs the distillation: a model rereads the whole conversation and merges its
durable facts into the customer's records.

**Why one Postgres database for everything?** The memory, the catalogue and the stock live in the same place. The
agent can combine "this customer is in Lyon" (memory) with "stock at the Lyon store" (catalogue) with no extra
service, and you can query, analyse, back up or erase everything in SQL.

**What's in the interface**

| Tab | Content |
|---|---|
| Demo walkthrough | 8 guided steps, each with an explanation and a "Go" button |
| Agent | the conversation, the customer's memory and the inspector (SQL, model, tools) |
| Data explorer | ready-made SQL queries on the tables (memory, vectors, semantic search, sizes), plus free read-only SQL |
| Architecture | diagram, memory building blocks, latency measured in the demo, Free Edition limits |
| Security & GDPR | security model and full erasure of a customer (right to be forgotten) |

**Code map**

| File | Role |
|---|---|
| `app/agent.py` | the agent and the steps of one turn (recall, agent, log) |
| `app/memory_selfmanaged.py` | **the memory**: checkpoints, store, memory tools, distillation, GDPR erasure |
| `app/catalogue_tools.py` | business tools (product search, stock) |
| `app/main.py` | API called by the interface |
| `app/platform_clients.py` | Lakebase connection with a renewed OAuth token, SQL tracing |
| `app/static/` | web interface (no build step) |
| `sql/` | database schema and the app's permissions |
| `scripts/` | installation, demo data, end-to-end test |
| `deploy.sh` | installation and deployment commands |

The code is commented in French.

---

## 3. Deploy on Free Edition, step by step

About **15 minutes**, most of it waiting. Commands work as-is on macOS and Linux. On Windows, use **WSL** or
**Git Bash**: the script is written in bash.

### Step 1: create a Free Edition account

Sign up on the [Free Edition page](https://docs.databricks.com/aws/en/getting-started/free-edition) with a personal
email address. Once you're logged in, copy your workspace URL from the browser address bar, for example
`https://dbc-1234abcd-5678.cloud.databricks.com`.

> Free Edition is free with no time limit and requires no payment. If you see "add a payment method", the
> account is most likely a **free trial** (credits valid for 28 days), not Free Edition.

### Step 2: install the tools

- **Databricks CLI** (command-line tool). See the
  [installation guide](https://docs.databricks.com/aws/en/dev-tools/cli/install):
  - macOS: `brew tap databricks/tap && brew install databricks`
  - Linux / macOS: `curl -fsSL https://raw.githubusercontent.com/databricks/setup-cli/main/install.sh | sh`
  - Windows: `winget install Databricks.DatabricksCLI`
- **Python 3.10 or later** (`python3 --version` to check).

### Step 3: connect the CLI to your workspace

```bash
databricks auth login --host https://dbc-1234abcd-5678.cloud.databricks.com --profile freetier
```

A browser window opens: log in with your Free Edition account. The CLI then saves a connection profile named
`freetier`, which every script uses.

### Step 4: prepare the package

Unzip the package, open a terminal in its folder, then install the Python dependencies used by the installation
scripts:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.in
./deploy.sh check        # checks the CLI, the connection and Python
```

### Step 5: install and deploy

```bash
./deploy.sh all
```

This single command:

1. **creates the Lakebase project** `sport-retail-agent-memory` (Postgres 17);
2. **prepares the database**: the `agent_memory` database, its three schemas, the fictitious catalogue with
   precomputed embeddings, and the LangGraph tables;
3. **creates the Databricks App** and declares the three models it may call;
4. **grants the app's identity** (service principal) only what it needs: use the project, read and write the memory,
   read the catalogue;
5. **deploys the code**, then **fills a demo history** for two customers, Camille and the Le Goff family. Inès stays
   empty for the live demo.

At the end, the script prints the app URL. You can rerun it without risk: each step checks what already exists.

### Step 6: open the app

Open the URL (log in with your Databricks account if asked) and start with the **Demo walkthrough** tab. Optional:
`./deploy.sh test` runs an end-to-end test (conversation, memory, distillation, forgetting, erasure) on the deployed
app.

### Day-to-day commands

| Command | Use |
|---|---|
| `./deploy.sh status` | app URL and state |
| `./deploy.sh start` / `stop` | start or stop the app (on Free Edition, it stops by itself after 24 h) |
| `./deploy.sh deploy` | redeploy after changing the code |
| `./deploy.sh local` | run the app on your machine (`http://127.0.0.1:8794`), connected to the same database |

### Clean up

```bash
databricks apps delete sport-retail-agent-memory -p freetier
databricks postgres delete-project projects/sport-retail-agent-memory -p freetier          # recoverable for a few days
databricks postgres delete-project projects/sport-retail-agent-memory --purge -p freetier  # permanent, frees the name
```

A plain `delete-project` keeps the project recoverable for a few days and reserves its name; `--purge` deletes it
permanently (irreversible) so the name can be reused right away.

---

## 4. Free Edition limits, and how the app adapts

| Limit | Impact on the demo |
|---|---|
| **One Lakebase project** per account | memory, catalogue and log share the same project. If you already have a project, delete it, or set `LB_PROJECT=<its name>` and update `LB_ENDPOINT` in `app/app.yaml`. |
| Lakebase project: **512 MB per branch**, **1 CU** compute that goes to sleep (values observed on the project) | the demo uses a few MB. The first message after a sleep takes a few extra seconds. |
| **3 apps** per account; an app **stops 24 h** after it starts or is redeployed | run `./deploy.sh start` before a demo. |
| **Daily quota** | when it's exceeded, compute is cut until the next day ("you have hit your free daily limit"). The catalogue embeddings are precomputed to save quota. |
| **Limited set of models** (not every Databricks model, and no Unity AI Gateway model services) | the agent uses **Qwen3.5 122B**: of the models tested, it's the one that calls tools reliably without inventing products. Distillation uses **Qwen3-Next 80B**, which is faster for summarising. A turn takes about 7 to 18 seconds. |
| Databricks' **managed agent memory** (Beta) can't distil on Free Edition | this version stays **100% self-managed**: you own and control the memory tables. |

Source: [Free Edition limitations](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations).

---

## 5. Troubleshooting

| Message or symptom | Cause and fix |
|---|---|
| `profil « freetier » non connecté` / `profile "freetier" not logged in` | redo step 3. |
| `CLI trop ancienne` / `CLI too old` | update the Databricks CLI (step 2). |
| `you've exhausted your available credits... add a payment method` | the account is most likely a **free trial** with no credits left, not Free Edition: create a Free Edition account. |
| `you have hit your free daily limit` | daily quota reached: try again the next day. |
| The app shows an error or no longer answers | it may have stopped after 24 h: `./deploy.sh start`. Otherwise check its logs in the workspace, under **Compute → Apps → sport-retail-agent-memory → Logs**. |
| `A project ... already exists` or a quota error on Lakebase | Free Edition allows one project: reuse it (see section 4) or delete the old one. |
| `permission denied` in the app | rerun `./deploy.sh setup`, which re-grants the app's permissions. |

---

## 6. Going further

- **Lakebase branches.** Create a copy of the database in a few seconds to test a new version of the agent on real
  memories, without touching production.
- **Standard workspace.** The same app can use the models of Unity AI Gateway: set `LLM_API=gateway` and `LLM_MODEL`
  in `app/app.yaml`.
- **Analytics.** The conversations and memories are Postgres tables, so they can feed the lakehouse for analysis.
