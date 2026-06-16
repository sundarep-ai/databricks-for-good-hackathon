# Deploy to Databricks — end-to-end runbook

Port the whole project to Databricks and run it as a Databricks **App** with the
Lakebase-served screen and the OpenAI chat agent (web search + Genie).

```
 local pipeline ──► CSVs ──► UC Volume ──► Delta tables (data_readiness.desk.*)
                                              │           │
                                   ┌──────────┘           └──────────┐
                                   ▼                                  ▼
                            Genie Space                      Lakebase synced tables
                            (NL → SQL)                       + native reviewer_decisions
                                   │                                  │
                                   └──────────┐        ┌──────────────┘
                                              ▼        ▼
                                        Databricks App (FastAPI + React)
                                        • screen served from Lakebase
                                        • chat agent: OpenAI + web_search + Genie
```

There are **9 phases**. Phases 3–5 (Genie, Lakebase, secret) are the "in detail"
parts you'll do in the UI; the values they produce are collected in **§"Give me
these"** at the end.

Conventions: catalog `data_readiness`, schema `desk`, CLI profile `DEFAULT`.
Run Python via the project venv: `./hack/Scripts/python.exe`.

---

## Phase 0 · Local prerequisites

```bash
# 0a. Re-authenticate the CLI (token is currently expired)
databricks auth login --profile DEFAULT

# 0b. (only if you changed scoring) regenerate the 7 CSVs — order matters
cd pipeline
../hack/Scripts/python.exe -m src.run --llm-evidence data/escore.csv
../hack/Scripts/python.exe -m src.issues
../hack/Scripts/python.exe -m src.profile
cd ..
# The out/*.csv already exist, so you can skip 0b unless you changed the logic.

# 0c. Build the frontend (the App runtime will NOT run npm — dist must exist)
cd app/frontend && npm install && npm run build && cd ../..
```

---

## Phase 1 · Load the Delta tables (source of truth for Genie *and* Lakebase)

```bash
# 1a. Create catalog / schema / volume
#     Run databricks/01_setup_catalog.py in the workspace (Workspace → import → Run),
#     or as a job. It creates: data_readiness, data_readiness.desk, volume `raw`.

# 1b. Upload the 6 CSVs into the volume
bash app/upload_data.sh        # uses profile DEFAULT; copies to /Volumes/data_readiness/desk/raw

# 1c. Build the Delta tables
#     Run databricks/02_load_tables.py in the workspace.
```

Result — these 6 tables exist (Genie + Lakebase read them):
`data_readiness.desk.`{`readiness_summary`, `column_profile`, `review_queue`,
`facility_issues`, `claims`, `facilities`}.
(`02_load_tables` also makes a Delta `reviewer_decisions`, but for this deploy the
**writable** decisions table lives in Lakebase — see Phase 4.)

---

## Phase 2 · SQL warehouse

Use an existing **Serverless** (or Pro) SQL warehouse, or create one (SQL →
Warehouses → Create). Note its **warehouse id** — the trailing segment of the
HTTP path `…/warehouses/<ID>`. Genie executes on it and the synced-table jobs use it.

➡ **gives `DATABRICKS_WAREHOUSE_ID`**

---

## Phase 3 · Genie Space  *(detailed — UI)*

1. **Genie** (left nav) → **New**.
2. **Tables** → add exactly these (search by name):
   ```
   data_readiness.desk.review_queue
   data_readiness.desk.facility_issues
   data_readiness.desk.claims
   data_readiness.desk.facilities
   data_readiness.desk.readiness_summary
   ```
3. **Settings → SQL warehouse** → pick the warehouse from Phase 2.
4. **Sample questions** (boosts demo quality — add these as starter questions):
   - "Which states have the most flagged facilities?"
   - "Top 10 facilities by leverage"
   - "How many claims are disputed vs verified?"
   - "Average coherence by state for merged records"
5. (Recommended) **Instructions** box: paste a couple of lines so Genie knows the grain:
   > "Each row in `claims` is one (facility, specialty) capability claim with a trust
   > score and badge. `review_queue` has one row per flagged facility (ranked by
   > `leverage`). `facility_issues` has one row per (facility, issue_type)."
6. Open the space and **copy the Space ID** from the URL: `…/genie/rooms/<SPACE_ID>`.
7. **Test** it in the UI with a sample question to confirm it returns SQL + rows.

**Permissions** (do after Phase 6 when the app SP exists): Share the space →
grant the **app's service principal** **Can Run**.

➡ **gives `GENIE_SPACE_ID`**

---

## Phase 4 · Lakebase  *(detailed — UI + one SQL script)*

### 4a. Create the instance
**Compute → Database instances → Create database instance**.
- Name e.g. `readiness-pg`, capacity `CU_1`, not stopped.
- Wait until **Available**. Note the **instance name**.

➡ **gives `LAKEBASE_INSTANCE_NAME`** · database is `databricks_postgres` (default).

### 4b. Create the 6 synced tables (reverse ETL from Delta → Postgres)
For **each** of the six tables below: **Catalog Explorer** → open the table →
**Create → Synced table** (or from the database-instance page → **Create synced
table**). Set the target to the **same** database + schema + name, every time:

| Source (Delta) | Target db | Target schema | Target table | Mode |
|---|---|---|---|---|
| `data_readiness.desk.review_queue`      | `databricks_postgres` | `public` | `review_queue`      | Snapshot |
| `data_readiness.desk.facility_issues`   | `databricks_postgres` | `public` | `facility_issues`   | Snapshot |
| `data_readiness.desk.claims`            | `databricks_postgres` | `public` | `claims`            | Snapshot |
| `data_readiness.desk.facilities`        | `databricks_postgres` | `public` | `facilities`        | Snapshot |
| `data_readiness.desk.readiness_summary` | `databricks_postgres` | `public` | `readiness_summary` | Snapshot |
| `data_readiness.desk.column_profile`    | `databricks_postgres` | `public` | `column_profile`    | Snapshot |

- **Primary key** when asked: `review_queue`/`facilities`/`facility_issues` → `unique_id`
  (use `issue_id` for `facility_issues` if `unique_id` isn't unique); `claims` → no natural
  PK, let it use the default; `readiness_summary` → `metric`; `column_profile` → `column`.
- "Snapshot" is fine for a demo (one-shot copy). Use "Triggered" if you'll re-sync
  after re-running the pipeline.

➡ **schema is `public`** → `LAKEBASE_SCHEMA=public`, `LAKEBASE_DATABASE_NAME=databricks_postgres`.

### 4c. Create the native, writable decisions table
The app **writes** decisions, so this one is NOT a synced table. Open the instance
in the **SQL editor** (or `psql`), select db `databricks_postgres` / schema `public`,
and run [`databricks/03_lakebase_reviewer_decisions.sql`](databricks/03_lakebase_reviewer_decisions.sql).

### 4d. Grant the app's service principal Postgres access *(do after Phase 6)*
Lakebase maps Databricks identities to Postgres roles. The app SP must be able to
read the synced tables and read/write the decisions table. In the Lakebase SQL editor:
```sql
-- replace <APP_SP> with the app's service-principal identity (its role name in
-- Postgres — see `databricks apps get` → service_principal_* ; list roles with \du)
GRANT USAGE ON SCHEMA public TO "<APP_SP>";
GRANT SELECT ON ALL TABLES IN SCHEMA public TO "<APP_SP>";
GRANT SELECT, INSERT ON public.reviewer_decisions TO "<APP_SP>";
```
(Also grant the SP **Can connect** on the instance via the instance's Permissions UI.)

---

## Phase 5 · OpenAI key as a secret

```bash
databricks secrets create-scope readiness-desk
databricks secrets put-secret readiness-desk openai_api_key --string-value 'sk-...'
```
You'll bind this as an app **Secret resource** (key `openai-api-key`) in Phase 6.

➡ **gives** the secret at `readiness-desk / openai_api_key`.

---

## Phase 6 · Create the App, attach resources, grant permissions

```bash
# 6a. Create the app (provisions its service principal). MEDIUM compute is plenty.
databricks apps create data-readiness-desk --compute-size MEDIUM

# 6b. Find the app's service principal (needed for the grants above)
databricks apps get data-readiness-desk -o json | grep -i service_principal
```

**6c. Attach resources** (App page → **Edit** → **Resources** → *Add resource*),
using these **keys** (they match `app.yaml`'s `valueFrom`):

| Resource type | Key | Points at | Permission |
|---|---|---|---|
| SQL warehouse | `sql-warehouse` | the Phase-2 warehouse | Can use |
| Database | *(any)* | the Phase-4 Lakebase instance | Can connect |
| Secret | `openai-api-key` | scope `readiness-desk`, key `openai_api_key` | Can read |

**6d. Grant the app SP the remaining permissions**
- Genie space → **Can Run** (Phase 3).
- UC: `GRANT USE CATALOG ON data_readiness`, `USE SCHEMA ON data_readiness.desk`,
  and `SELECT` on the 5 Genie tables — so Genie can run as the SP.
- Lakebase Postgres grants (Phase 4d).

**6e. Fill in `app/app.yaml`** the two placeholders (I can do this once you send me
the values, or edit directly):
```yaml
  - name: LAKEBASE_INSTANCE_NAME
    value: "readiness-pg"            # ← your instance name
  - name: GENIE_SPACE_ID
    value: "01ef...."                # ← your Genie space id
```
(`OPENAI_API_KEY`, `DATABRICKS_WAREHOUSE_ID` are already wired via `valueFrom`;
`LAKEBASE_DATABASE_NAME`/`LAKEBASE_SCHEMA` default to `databricks_postgres`/`public`.)

---

## Phase 7 · Deploy

```bash
# Builds frontend, syncs source to the workspace, deploys. (See app/deploy.sh.)
APP_NAME=data-readiness-desk bash app/deploy.sh
```
What it does: `npm run build` → `databricks sync app/ /Workspace/Users/<you>/data-readiness-desk`
(node_modules/src excluded via `app/.gitignore`) → `databricks apps deploy … --source-code-path …`.

Manual equivalent:
```bash
cd app/frontend && npm run build && cd ..
databricks sync . /Workspace/Users/<you>/data-readiness-desk --full
databricks apps deploy data-readiness-desk --source-code-path /Workspace/Users/<you>/data-readiness-desk
```

---

## Phase 8 · Verify

```bash
databricks apps get data-readiness-desk -o json | grep -E '"(url|app_status|compute_status)"'
databricks apps logs data-readiness-desk            # tail logs if anything is off
```
Open the URL and confirm:
1. Header pill shows **Lakebase** (green) → screen is served from Postgres.
2. Overview + Review Queue load (data is coming from the synced tables).
3. Make a reviewer decision → it persists and the queue status flips to
   partial/complete (write went to the native Lakebase table).
4. Open the **Assistant** dock (right):
   - dataset question ("top states by flagged facilities") → shows **Genie SQL + table**;
   - world question ("WHO dialysis guidelines") → shows **web-search** answer + sources.

`GET /api/health` → `{"backend":"lakebase"}`; `GET /api/chat/health` →
`{"configured":true,"genie":true,...}`.

---

## Give me these (to finalize `app.yaml` and sanity-check)

```
GENIE_SPACE_ID          =
LAKEBASE_INSTANCE_NAME   =
LAKEBASE_DATABASE_NAME   = databricks_postgres        (unless you changed it)
LAKEBASE_SCHEMA          = public                     (the synced-table schema)
DATABRICKS_WAREHOUSE_ID  =
App service principal    =                            (from `databricks apps get`)
OpenAI secret            = readiness-desk / openai_api_key   (confirm created)
```

## Troubleshooting
| Symptom | Fix |
|---|---|
| Pill shows **local** not Lakebase | `LAKEBASE_INSTANCE_NAME` not set / Lakebase import failed — check `databricks apps logs` |
| Chat: "OPENAI_API_KEY is not set" | Secret resource not attached as key `openai-api-key`, or SP lacks Can read |
| Chat: Genie errors / empty | SP missing **Can Run** on space, or `SELECT` on the 5 tables, or warehouse stopped |
| Lakebase `permission denied for table` | run the Phase-4d `GRANT`s for the app SP role |
| 500 on screen load | a synced table missing / wrong `LAKEBASE_SCHEMA`; verify the 6 tables exist in `public` |
| `web_search` tool rejected | set `OPENAI_WEB_SEARCH_TYPE=web_search_preview` (model-dependent) |
