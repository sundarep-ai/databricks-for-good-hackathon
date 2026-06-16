# Data Readiness Desk — Track 4

> **What needs to be fixed before this facility dataset can be trusted for planning?**

A self-contained Databricks application that **profiles, reviews, and improves** an
LLM-extracted dataset of ~10,000 Indian healthcare facilities. It surfaces
**contradictions, suspicious claims, sparse fields, and high-leverage records**, runs a
**flagged-record review queue**, and **persists reviewer decisions to Delta** for
downstream use.

This `final/` folder contains everything needed to run the project start-to-end —
the scoring pipeline, the web app, and the Databricks setup notebooks.

**Also included** (see [`SETUP_AGENT_LAKEBASE.md`](SETUP_AGENT_LAKEBASE.md) to provision):
- **Readiness Assistant** — a chat dock (right side, all pages) powered by an OpenAI agent
  with **web search** + a **Databricks Genie** tool over our tables; answers are grounded in
  the SQL Genie runs (shown inline).
- **Lakebase serving** — the screen is served from **Lakebase (Postgres)**: analytical tables
  arrive as **synced tables** (reverse ETL from Delta) and `reviewer_decisions` is a **native,
  writable** Postgres table for instant, transactional review status.

---

## Table of contents

1. [The problem](#1-the-problem)
2. [The idea in one picture](#2-the-idea-in-one-picture)
3. [What the app does](#3-what-the-app-does)
4. [Folder layout](#4-folder-layout)
5. [End-to-end data flow](#5-end-to-end-data-flow)
6. [Quickstart — run locally (no Databricks)](#6-quickstart--run-locally-no-databricks)
7. [Reproduce the data tables](#7-reproduce-the-data-tables)
8. [Deploy to Databricks](#8-deploy-to-databricks)
9. [How the signals are computed](#9-how-the-signals-are-computed)
10. [Data tables & API reference](#10-data-tables--api-reference)
11. [Configuration](#11-configuration)
12. [Troubleshooting](#12-troubleshooting)

---

## 1. The problem

`facilities.csv` was built by scraping dozens of web pages per facility and having an LLM
extract structured fields. Because many unrelated URLs feed each row, the **dominant
failure is over-clustering**: a single row is often *several different real facilities
fused together*, with contradictory geography and evidence that belongs to other hospitals.

A planner who trusts these rows blindly will misallocate resources. Before this dataset can
be used, someone has to answer: *which records are wrong, how wrong, and which ones matter
most to fix?* This app makes that triage fast, evidence-based, and auditable.

## 2. The idea in one picture

```
 raw scraped/LLM dataset
        │
        ▼
 ┌─────────────────────────┐   the unit of trust is a (facility, specialty) CLAIM,
 │  scoring engine (src/)  │   not the row. Row "coherence" (is this even one place?)
 │  coherence · evidence   │   gates everything. Every weight lives in config.py.
 │  geo checks · trust     │
 └─────────────────────────┘
        │  claims.csv · rows.csv · facilities_clean.csv
        ▼
 ┌─────────────────────────┐   profile.py  → readiness scorecard + field completeness
 │  readiness layer        │   issues.py   → one row per (facility, issue) + a review
 │  (profile + issues)     │                  queue ranked by LEVERAGE (severity × reach)
 └─────────────────────────┘
        │  readiness_summary · column_profile · facility_issues · review_queue
        ▼
 ┌─────────────────────────┐   Overview page  +  Review Queue page  +  map
 │  Data Readiness Desk     │   reviewer decisions → reviewer_decisions (Delta, append-only)
 │  (FastAPI + React app)   │
 └─────────────────────────┘
```

The scoring engine is reused as the app's **detection backend** — coherence, evidence
tiers, the same-facility flag, and the India-Post geo checks are exactly the signals a
data-readiness reviewer needs.

## 3. What the app does

**Two pages:**

| Page | Answers |
|------|---------|
| **Overview** | A readiness scorecard (12 KPIs incl. a composite 0–100 score), field-completeness bars, claim / issue / evidence-tier distributions, and a **map** of *where* the unreliable records are (colored by issue, sized by leverage). |
| **Review Queue** | A filterable work list ranked by **leverage**, a record-detail panel showing the facility's claims + **verbatim citations** + the geo conflict on a mini-map, and a **decision form** (accept / reject / needs-split / fix-field / defer) persisted to Delta. |

**Issues surfaced** (the Track-4 asks, mapped to concrete rules):

| Issue type | Category | Rule |
|---|---|---|
| `merged_record` | Contradiction | coherence < 0.5 (several facilities fused into one row) |
| `geo_conflict` | Contradiction | coordinates / pincode / state disagree |
| `disputed_claims` | Suspicious claim | evidence describes a *different* facility |
| `sparse_evidence` | Sparse field | ≥ 60% of claims have no supporting text (evidence tier 0) |
| `missing_geo` | Sparse field | no usable latitude/longitude |
| `future_date` | Quality | "last updated" date is in the future |
| `offtopic_source` | Quality | real-estate / insurance / travel / marketplace source domains |

**Leverage** ranks *which records to fix first* = `Σ(issue severity weight) × (1 + claims affected)`,
min-max scaled to 0–100. Severe issues on records with many claims float to the top.

## 4. Folder layout

```
final/
├── README.md                  ← you are here
│
├── pipeline/                  ← the local scoring + readiness pipeline (Python)
│   ├── src/                   ← config, clean, geo, features, heuristic,
│   │                            llm_evidence, run, profile, issues, utils
│   ├── data/                  ← source inputs (facilities.csv, india_post, nfhs, escore)
│   ├── out/                   ← generated tables (consumed by the app + notebooks)
│   └── requirements.txt
│
├── app/                       ← the Databricks App (FastAPI + React)
│   ├── app.py                 ← FastAPI: serves the SPA + JSON API
│   ├── backend.py             ← SqlBackend (Delta) | MockBackend (local CSV)
│   ├── app.yaml               ← Databricks Apps config (catalog/schema/warehouse)
│   ├── requirements.txt
│   ├── upload_data.sh         ← push generated tables to the UC volume
│   └── frontend/              ← Vite + React (react-leaflet map, recharts, router)
│       ├── src/  ·  dist/     ← dist/ is prebuilt so the app serves immediately
│       └── package.json
│
└── databricks/                ← run these in the workspace
    ├── 01_setup_catalog.py    ← create catalog `data_readiness` + schema `desk` + volume
    ├── 02_load_tables.py      ← load CSVs → Delta + create `reviewer_decisions`
    └── facility_claim_evidence.sql  ← the ai_query step that produces escore.csv
```

## 5. End-to-end data flow

```
data/facilities.csv ─┐
data/india_post...   ├─► src.run ──► out/claims.csv, out/rows.csv, out/facilities_clean.csv
data/nfhs...         │              (per-claim trust, coherence, badges, citations)
data/escore.csv ─────┘                         │
   ▲ (LLM evidence, from                        ├─► src.profile ──► readiness_summary.csv
   │  databricks/facility_claim_evidence.sql)   │                   column_profile.csv
   │                                            └─► src.issues  ──► facility_issues.csv
                                                                    review_queue.csv
                                                         │
   app reads these 6 tables ◄────────────────────────────┘
   • locally  : MockBackend reads pipeline/out/*.csv
   • deployed : notebooks load them into Delta; SqlBackend queries the warehouse
```

`escore.csv` is the export of the **`facility_claim_evidence.sql`** `ai_query` step run on
Databricks (the LLM acts only as an *evidence extractor* — it returns an evidence tier,
verbatim citation spans, and a same-facility flag that feed the transparent rules; it never
emits a trust number). A lexical fallback runs if you omit it.

## 6. Quickstart — run locally (no Databricks)

The repo ships with `pipeline/out/` already generated, so you can run the app immediately
in **mock mode** (it reads the CSVs directly; decisions are written to
`pipeline/out/reviewer_decisions.csv`).

```bash
# from final/

# 1. Python deps for the app (FastAPI + uvicorn). Use any Python 3.10+ / venv.
pip install -r app/requirements.txt

# 2. Build the React frontend once (Node 18+). Skip if app/frontend/dist already exists.
cd app/frontend && npm install && npm run build && cd ../..

# 3. Run the app in local (mock) mode
cd app
USE_MOCK=true python -m uvicorn app:app --port 8000
#   → open http://localhost:8000
```

Frontend hot-reload during development: `cd app/frontend && npm run dev`
(Vite proxies `/api` to `http://localhost:8000`).

## 7. Reproduce the data tables

Only needed if you change the scoring logic or the source data. The `out/` tables are
already present.

```bash
# from final/pipeline   (Python 3.10+ with: pip install -r requirements.txt)

# trust scores + coherence + citations  (LLM evidence joined in)
python -m src.run --llm-evidence data/escore.csv
#   → out/claims.csv, out/rows.csv, out/facilities_clean.csv
#   (omit --llm-evidence to use the lexical fallback)

# issue detection + review queue (ranked by leverage)
python -m src.issues
#   → out/facility_issues.csv, out/review_queue.csv

# dataset profile (scorecard + field completeness)
# run AFTER issues: the readiness / review-burden split folds in the issue queue
python -m src.profile
#   → out/readiness_summary.csv, out/column_profile.csv
```

To regenerate `escore.csv` itself, run `databricks/facility_claim_evidence.sql` on a
Databricks SQL warehouse and export the result.

## 8. Deploy to Databricks

```bash
# 0. authenticate (opens a browser)
databricks auth login --profile DEFAULT

# 1. create catalog / schema / volume
#    → run databricks/01_setup_catalog.py in the workspace
#      (creates catalog `data_readiness`, schema `desk`, volume `raw`)

# 2. stage the generated tables into the volume
bash app/upload_data.sh

# 3. build the Delta tables + the empty reviewer_decisions table
#    → run databricks/02_load_tables.py in the workspace

# 4. set your SQL warehouse HTTP path in app/app.yaml, then deploy the app
cd app
databricks apps deploy
```

> **`app.yaml` defaults:** catalog `data_readiness`, schema `desk`, warehouse
> `/sql/1.0/warehouses/<id>`. **Replace the warehouse path with your own**
> (Databricks SQL → your warehouse → *Connection details* → *HTTP path*). In production
> leave `USE_MOCK` unset so the SQL backend is used; host + OAuth are injected by the
> Apps runtime. `CREATE CATALOG` needs metastore privileges — if you lack them, point
> `DB_CATALOG` at an existing catalog and just create the schema.

## 9. How the signals are computed

The score is **transparent and auditable** — every weight and threshold lives in
`pipeline/src/config.py`.

- **Unit of trust = a `(facility, specialty)` claim.** Row **coherence `C`** ("is this one
  real place?") multiplies everything, so a merged/contaminated row can never yield a
  confident claim no matter how rich its text.
- **Trust** `= C · (0.45·E + 0.15·A + 0.15·I + 0.15·S + 0.10·R)` where
  E = evidence tier (LLM), A = source authority, I = independent corroboration,
  S = India-Post address consistency, R = recency.
- **Badges:** Verified ≥ 0.75 · Likely ≥ 0.5 · Claimed ≥ 0.25 · Unsupported < 0.25 ·
  **Disputed** = evidence about a different facility / contradictory geography.
- **Readiness score (0–100)** =
  `35%·coherent-share + 30%·(1−dispute-rate) + 20%·(1−no-evidence-rate) + 15%·mean-coherence`.

`config.TODAY` is fixed (2026-06-15) so date checks (future dates, recency decay) are
deterministic.

## 10. Data tables & API reference

**Delta tables (loaded by `02_load_tables.py`; mirrored 1:1 by the local CSVs):**

| Table | Grain | Key columns |
|---|---|---|
| `readiness_summary` | one row per KPI | metric, label, value, unit, severity, group |
| `column_profile` | one row per field | column, label, group, fill_rate, missing_pct, severity |
| `review_queue` | one per flagged facility | unique_id, name, state, lat/lon, coherence, n_claims, n_disputed, primary_issue, severity_max, leverage |
| `facility_issues` | one per (facility, issue) | unique_id, issue_type, severity, n_claims_affected, detail, evidence_snippet, suggested_action |
| `claims` | 118k | unique_id, specialty, trust, coherence, tier, same_facility, badge, citations |
| `facilities` | 10k (from `facilities_clean`) | full cleaned facility record |
| `reviewer_decisions` | append-only | decision_id, unique_id, issue_type, decision, note, reviewer, decided_at |

**HTTP API** (served by `app.py`):

| Method · Route | Purpose |
|---|---|
| `GET /api/health` | backend mode (sql/mock) + catalog/schema |
| `GET /api/summary` | readiness KPIs |
| `GET /api/columns` | field completeness profile |
| `GET /api/distributions` | badge / issue-type / evidence-tier counts |
| `GET /api/map` | per-state aggregates + flagged-facility points |
| `GET /api/meta` | distinct issue types / states / decision enums (filter options) |
| `GET /api/queue` | filterable queue (`issue_type, state, severity, status, search, limit, offset`) |
| `GET /api/facilities/{id}` | facility detail: fields + claims + issues + decision history |
| `GET /api/decisions` | recent decisions |
| `POST /api/decisions` | persist a reviewer decision |

## 11. Configuration

| Env var | Default | Used by |
|---|---|---|
| `USE_MOCK` | unset | `true` forces the local-CSV backend |
| `READINESS_DATA_DIR` | `../pipeline/out` | mock backend's table directory |
| `DB_CATALOG` / `DB_SCHEMA` | `data_readiness` / `desk` | SQL backend table namespace |
| `DATABRICKS_HTTP_PATH` | (in `app.yaml`) | SQL warehouse for the deployed app |

## 12. Troubleshooting

| Symptom | Fix |
|---|---|
| App shows "Data not loaded yet" | Generate `pipeline/out/*.csv` (§7), or set `READINESS_DATA_DIR`. |
| Frontend 404 / "Frontend not built" | `cd app/frontend && npm install && npm run build`. |
| `databricks` token invalid | `databricks auth login --profile DEFAULT`. |
| Deployed app can't read tables | Run notebooks 01 → 02; confirm the warehouse path in `app.yaml` and SP permissions. |
| `CREATE CATALOG` fails | Use an existing catalog: set `DB_CATALOG` and create only the schema. |
