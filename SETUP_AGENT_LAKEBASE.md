# Setup — Chat Agent (Genie + web search) & Lakebase serving

Two new capabilities were added to the app:

1. **Readiness Assistant** — a chat dock (right side, all pages) backed by an
   OpenAI agent with two tools: **web search** (OpenAI hosted) and **Genie**
   (Databricks Genie over our Delta tables). It answers dataset questions with
   SQL-grounded results and external questions with live web search.
2. **Lakebase serving** — the screen is served from **Lakebase (Postgres)**:
   the analytical tables come in as **synced tables** (reverse ETL from Delta)
   and `reviewer_decisions` is a **native, writable** Postgres table.

The code is wired and env-driven. You provision the infra in the UI; then hand
me the values in **§5** and I'll drop them into `app/app.yaml` / your env.

> Prereq: Delta tables exist in `data_readiness.desk.*` (run `databricks/01_setup_catalog`
> then `02_load_tables` after uploading the CSVs — see main README §6–7). Genie and the
> Lakebase synced tables both read from these.

---

## 1. SQL warehouse
Use an existing **Serverless/Pro** SQL warehouse or create one. Note its **warehouse id**
(Warehouse → Connection details → the id at the end of the HTTP path). Genie executes on it.

## 2. Genie Space  →  gives me `GENIE_SPACE_ID`
Genie → **New** → add these tables:
```
data_readiness.desk.review_queue
data_readiness.desk.facility_issues
data_readiness.desk.claims
data_readiness.desk.facilities
data_readiness.desk.readiness_summary
```
- Bind it to the warehouse from §1.
- (Optional but great for the demo) add sample questions:
  *"Which states have the most flagged facilities?"*,
  *"Top 10 facilities by leverage"*,
  *"How many claims are disputed vs verified?"*
- Open the space → copy the **Space ID** from the URL (`/genie/rooms/<SPACE_ID>`).
- Grant the **app's service principal** `CAN RUN` on the space.

## 3. Lakebase instance + synced tables  →  gives me instance/db/schema
1. **Compute → Database instances → Create** (e.g. `CU_1`). Note the **instance name**.
2. **Create synced tables** (Catalog → the instance, or the "Create synced table" flow) for
   each of these, all into the **same database + schema** (suggest db `databricks_postgres`,
   schema `public`), keeping the **same table names**:

   | Source (Delta) | Target (Lakebase) | Mode |
   |---|---|---|
   | `data_readiness.desk.review_queue` | `…public.review_queue` | Snapshot/Triggered |
   | `data_readiness.desk.facility_issues` | `…public.facility_issues` | Snapshot/Triggered |
   | `data_readiness.desk.claims` | `…public.claims` | Snapshot/Triggered |
   | `data_readiness.desk.facilities` | `…public.facilities` | Snapshot/Triggered |
   | `data_readiness.desk.readiness_summary` | `…public.readiness_summary` | Snapshot/Triggered |
   | `data_readiness.desk.column_profile` | `…public.column_profile` | Snapshot/Triggered |

3. **Create the native decisions table**: open the instance in the SQL editor (or psql),
   pick the same db/schema, and run [`databricks/03_lakebase_reviewer_decisions.sql`](databricks/03_lakebase_reviewer_decisions.sql).
4. Grant the **app's service principal** access to the instance (Can connect & create).

## 4. OpenAI key as an app secret
Create a secret and bind it as an app **Secret resource** with key **`openai-api-key`**
(or, for a quick demo, set `OPENAI_API_KEY` as a plain env value in `app.yaml`).

## 5. ⟶ Hand these back to me
```
GENIE_SPACE_ID         = 01ef...           # from §2
LAKEBASE_INSTANCE_NAME = <instance name>   # from §3.1
LAKEBASE_DATABASE_NAME = databricks_postgres   (or your choice)
LAKEBASE_SCHEMA        = public            (the schema the synced tables landed in)
DATABRICKS_WAREHOUSE_ID= <warehouse id>    # from §1 (or bind the sql-warehouse resource)
OpenAI key             = bound as secret `openai-api-key`  (or paste if using a plain value)
```
I'll set these in `app/app.yaml` (resources + env), then we deploy with
`databricks apps deploy` and demo both the Lakebase-served screen and the agent.

---

## Backend selection (automatic)
`get_backend()` picks the serving layer in this order: **Lakebase** (if
`LAKEBASE_INSTANCE_NAME` set) → **SQL warehouse / Delta** (if `DATABRICKS_WAREHOUSE_ID`/
`DATABRICKS_HTTP_PATH` set) → **local CSV mock** (`USE_MOCK=true`). The header pill
shows which one is live (Lakebase / Delta / local).

## Local smoke test of the agent (no Lakebase needed)
```bash
export OPENAI_API_KEY=sk-...        # your key
export GENIE_SPACE_ID=01ef...       # optional; without it the agent still web-searches
export USE_MOCK=true                # serve the screen from local CSVs
cd app && ../hack/Scripts/python.exe -m uvicorn app:app --port 8000
```
Genie calls additionally need a valid Databricks login (`databricks auth login --profile DEFAULT`).
