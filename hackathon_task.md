# Data Readiness Desk — Presenter's Guide (Track 4)

> **Read this top to bottom once.** It contains everything needed to present the project
> with zero prior context: the story, the architecture, the exact data-cleaning rules, the
> full trust-score math, every dashboard number, a click-by-click demo script, and a Q&A
> cheat sheet. Live app: **https://data-readiness-desk-7474645282975118.aws.databricksapps.com**

---

## 0. The 60-second pitch (say this first)

> "We were given a dataset of ~10,000 Indian healthcare facilities that was **scraped from
> the web and assembled by an LLM**. The problem: it's not trustworthy. Because dozens of
> unrelated web pages feed each row, the dominant failure is **over-clustering** — a single
> 'facility' is often **several different real hospitals fused into one record**, with
> contradictory locations and capabilities that actually belong to other facilities.
>
> A health planner who trusts these rows blindly will misallocate resources. So we built the
> **Data Readiness Desk**: it scores every claim a facility makes (does this hospital *really*
> do dialysis, ICU, oncology?), flags the records that would mislead a planner, ranks them by
> how much they matter, and routes them to a human reviewer. The key insight is that **the
> unit of trust is a (facility, specialty) _claim_, not the row** — and a 'is this even one
> real place?' **coherence** score gates everything.
>
> On top of that we added an **AI assistant** (OpenAI agent with web search + a Databricks
> Genie tool over our tables) and serve the whole app from **Lakebase** (Databricks' managed
> Postgres), writing reviewer decisions back transactionally."

---

## 1. The problem (Track 4)

- Source file: `facilities.csv` — ~10k Indian healthcare facilities, each built by scraping
  many web pages per facility and having an LLM extract structured fields (name, location,
  specialties, doctors, beds, equipment, procedures, etc.).
- **Dominant failure mode: over-clustering / entity-resolution errors.** One row frequently
  merges several real facilities, so:
  - geography contradicts itself (the state implied by the pincode ≠ the state in the
    address ≠ the state of the coordinates),
  - evidence (the scraped text) describes a *different* hospital than the row's name,
  - capability claims (specialties) are asserted with no supporting evidence.
- Other corruptions present: **column-shifted rows** (ingestion misalignment), **future or
  impossible dates**, **out-of-range coordinates/numbers**, and **off-topic source domains**
  (real-estate / insurance / travel sites feeding a "hospital" record).
- The question the app answers: **"Which records are wrong, how wrong, and which ones matter
  most to fix?"** — triage that is fast, evidence-based, and auditable.

---

## 2. The core idea (the thing to emphasize)

1. **Claim-level trust.** We don't score rows; we score **(facility, specialty) claims**.
   A planner cares whether a hospital *truly* has dialysis/ICU/oncology — not whether the row
   "looks plausible." ~118k claims across ~10k facilities.
2. **Coherence gates everything.** Before trusting any claim, we ask *"is this row even one
   real place?"* — a 0–1 **coherence** score. A low-coherence (likely-merged) row drags down
   the trust of **all** its claims, because its evidence can't be attributed reliably.
3. **Transparent, rule-based score.** The trust score is a documented weighted formula with
   every constant in one config file — **not** a black box. The LLM is used only to *extract
   evidence* (tier, citations, "does this text describe the same facility?"); the **scoring
   stays auditable**.
4. **Leverage-ranked human review.** Flagged records are ordered by **leverage = severity ×
   reach**, so reviewers fix the highest-impact records first. Decisions persist for downstream
   use.

---

## 3. Architecture & tech stack

```
 facilities.csv (scraped/LLM)
        │
        ▼   PYTHON PIPELINE  (pipeline/src, runs offline)
 ┌─────────────────────────────────────────────┐
 │ clean.py     → normalise / validate / flag   │
 │ features.py  → row signals: coherence, A,S,R │
 │ heuristic.py → per-claim E, I, trust, badge  │   ← LLM evidence (Databricks ai_query / Claude)
 │ run.py       → claims.csv, rows.csv          │     joined in here (tier, spans, same_facility)
 │ issues.py    → facility_issues, review_queue │
 │ profile.py   → readiness_summary, col profile│
 └─────────────────────────────────────────────┘
        │  6 CSV tables
        ▼   DATABRICKS
 Unity Catalog Delta  (data_readiness.desk.*)  ──►  Genie Space  (NL → SQL, agent's data tool)
        │
        ▼  loaded into
 Lakebase Autoscaling (Postgres)  ── serves the screen + native reviewer_decisions (OLTP)
        │
        ▼
 Databricks App: FastAPI (app/app.py) + React SPA (app/frontend)
        ├─ serves dashboards & review queue from Lakebase
        └─ /api/chat → OpenAI agent (gpt-4.1) with two tools: web_search + Genie
```

**Stack:** Python (pandas/numpy) scoring · Databricks Unity Catalog + SQL Warehouse · Databricks
**Genie** (NL→SQL) · **Lakebase Autoscaling** (managed Postgres) · **Databricks Apps** (FastAPI +
React/Vite) · **OpenAI** gpt-4.1 (Responses API: hosted `web_search` + a custom `genie_query` tool).

**Why three backends in the code (`app/backend.py`):** `MockBackend` (local CSVs, zero-dependency
dev), `SqlBackend` (Delta via SQL warehouse), `LakebaseBackend` (Postgres). The deployed app uses
**Lakebase**; the others make it runnable anywhere. Selection is automatic via env vars.

---

## 4. Data cleaning — exactly what was done (`pipeline/src/clean.py`)

Everything is deterministic. "Today" is **fixed at 2026-06-15** so re-runs are reproducible.

| Step | Rule | Why |
|---|---|---|
| **Load** | Read all columns as strings, treat `""` as null. | Avoid pandas mis-typing dirty data. |
| **Schema-shift flag** (`struct_shift`) | A well-formed row has `address_country = "India"` **AND** `address_countryCode = "IN"` **AND** `organization_type = "facility"`. If any fails → flagged. | Detects column-misaligned (shifted) rows from ingestion. **88 rows** flagged. |
| **List columns** | Robustly parse stringified lists (`specialties`, `procedure`, `equipment`, `capability`, `source_urls`, `websites`, `phone_numbers`, …) — never raise; malformed → best-effort. | Many list cells are doubled-quoted / truncated. |
| **Specialty dedup** | `specialties_dedup` = de-duplicated, order-preserving list of specialties; `specialty_raw_counts` = how many times each was mentioned. | Candidate claims + a corroboration signal (repeat mentions). |
| **Coordinates** | Parse `latitude`/`longitude` to float; keep only if inside the **India bounding box** (lat 6–38, lon 67–99); otherwise set to NULL. | Drops impossible/foreign coordinates. |
| **Pincode** | Strip non-digits; keep only if exactly **6 digits**, else NULL. | Indian pincodes are 6 digits. |
| **Dates** | Parse `recency_of_page_update`; **mask future (> today) or pre-1900 dates to null** for scoring, **but preserve** `recency_date_raw`, `recency_date_is_future`, `recency_date_is_invalid` as forensic flags. Same parsing for the social-media post date. | A future "last-updated" date is corruption — but you must keep the raw flag to *count* it (see KPI note below). |
| **Numerics** | `numberDoctors` 0–5000, `capacity` (beds) 0–5000, `yearEstablished` 1800–2026 — out-of-range → NULL. | Removes absurd values. |
| **State normalisation** | Map spelling/legacy variants to canonical India-Post state names (e.g. `ORISSA→ODISHA`, `PONDICHERRY→PUDUCHERRY`, `TAMILNADU→TAMIL NADU`). | Lets us compare states across fields. |

**One subtle but important fix the team made:** the original code masked future dates *and then
tried to count them from the masked column* — so the "corrupted dates" KPI was always 0. We split
the raw vs cleaned date so detection actually works (it now correctly finds the **1** future date).

**Post-load dedup (done at deployment):** `facilities` was de-duplicated to one row per
`unique_id` (10,077) and `claims` to one row per `(facility, specialty)` keeping the highest-trust
row (118,211) — so keys are unique for serving and the detail panel shows no repeats.

---

## 5. The trust score — full mathematical detail

> **This is the heart of the project.** Be ready to walk through it. Every constant below lives
> in `pipeline/src/config.py` (single source of truth, fully auditable).

### 5.1 The formula

For each **(facility, specialty) claim**:

```
raw_trust = wE·E + wA·A + wI·I + wS·S + wR·R
trust     = clip01( coherence × raw_trust )          # coherence GATES the claim
```

Weights (sum to 1.0):

| Component | Symbol | Weight | Meaning |
|---|---|---|---|
| **Evidence** | E | **0.45** | How strongly the scraped text supports this specialty. |
| **Authority** | A | 0.15 | How trustworthy the *sources* are. |
| **Independent corroboration** | I | 0.15 | Mentioned by multiple independent pieces of evidence. |
| **Spatial/State consistency** | S | 0.15 | Do the location fields agree? |
| **Recency** | R | 0.10 | How fresh is the data? |

`clip01(x)` = clamp to [0, 1]. **Coherence multiplies the whole thing** — a row that isn't
clearly one real place can't lend trust to its claims.

### 5.2 Evidence — E (weight 0.45, the dominant term)

Evidence is graded into **tiers**, each mapping to an E value (`TIER_TO_E`):

| Tier | Meaning | E |
|---|---|---|
| **0** | Specialty appears in a *list only* — **no supporting text**. | 0.10 |
| **1** | Asserted in prose (capability/description). | 0.40 |
| **2** | A **named procedure / service** is present. | 0.70 |
| **3** | **Named equipment AND a procedure** (physical infrastructure). | 0.95 |

How the tier is decided:
- **Preferred — LLM evidence** (`databricks/facility_claim_evidence.sql`): for each facility,
  a Databricks `ai_query` call (Claude on Foundation Model APIs) reads the assembled evidence text
  (description + capability + procedure + equipment) and, for each candidate specialty, returns
  `{tier 0–3, spans (verbatim citations), same_facility}`.
- **Offline fallback — lexical** (`heuristic.py:lexical_evidence`): keyword match using a
  specialty→synonyms lexicon + camelCase tokens. Tier 3 if the keyword is in **both** equipment
  and procedure; tier 2 if in procedure; tier 1 if in capability/description; else 0.
- **Attribution guard:** if the supporting evidence describes a **different** facility
  (`same_facility = false`), E is forced to tier-0 (0.10).

### 5.3 Authority — A (weight 0.15)

From the record's **source types** (`AUTH` weights): `mongo_facility`/`mongo_ngo` = 1.0,
`constant` = 0.8, `dynamic` (scraped) = 0.5, `overture` (map tiles) = 0.3.

```
a_base       = 0.7·max(source_weights) + 0.3·mean(source_weights)
offtopic_frac= fraction of source domains in the off-topic blocklist
               (real-estate/insurance/travel/marketplace: proptiger, policybazaar,
                makemytrip, indiamart, …)
gov_bonus    = +0.10 if a .gov.in/.nic.in domain is present, OR a domain matches the
               facility's name tokens (the facility's own site)
A            = clip01( a_base + gov_bonus − 0.15·offtopic_frac )
```

### 5.4 Independent corroboration — I (weight 0.15)

```
n_mentions = max( # distinct evidence spans , raw mention count of the specialty )
I = 0                                  if same_facility = false  OR  tier = 0
  = min( 1, n_mentions / 3 )           otherwise        (I_SATURATION = 3)
```
**Why the `tier = 0` gate matters:** a specialty with no supporting text shouldn't gain
"corroboration" just from being repeated in a list. This gate mathematically **caps a tier-0
claim's trust below 0.50**, so it can never read as "Likely" (a fix the team made — see 5.6).

### 5.5 Consistency (S) and Recency (R)

**S — spatial/state consistency** (weight 0.15): average of the available checks —
(a) is the pincode known to India-Post? (b) does the pincode's state equal the address's state?
(c) do the coordinates fall in the address's state? If no checks are possible, S = 0.5 (neutral).

**R — recency** (weight 0.10): from the most recent valid date (page update or social post):
```
age_years = (today − date) / 365.25
R = exp( −age_years / 5 )           # RECENCY_TAU = 5 years (half-life-ish decay)
R = 0.30  if no valid date          # RECENCY_NULL (neutral-low)
```

### 5.6 Badges (what the reviewer sees per claim)

Badge is derived from final `trust`, **with two guards**:

1. **Disputed** (set first, overrides) if `same_facility = false` **OR** (`tier ≥ 1` and
   `coherence < 0.15`) — i.e. evidence points elsewhere or the geography is contradictory.
2. Otherwise by trust thresholds: **Verified ≥ 0.75**, **Likely ≥ 0.50**, **Claimed ≥ 0.25**,
   else **Unsupported**.
3. **Evidence-aware ceiling** (a deliberate fix): a claim can't out-rank its evidence tier —
   **tier 0 caps at "Claimed", tier 1 caps at "Likely"**, tier 2–3 may reach "Verified".

### 5.7 Confidence band (separate from trust)

How *sure* we are about the claim, from 5 indicators — `[has_geo, tier ≥ 1, n_mentions ≥ 2,
valid_recency, coherence ≥ 0.5]`. Band = **high ≥ 0.70**, **med ≥ 0.40**, else **low** (mean of
the indicators).

### 5.8 Worked examples

- **Strong claim** (tier 2, coherent): E=0.70, A=0.8, I=0.67 (2 mentions), S=0.75, R=0.6,
  coherence=0.9 → raw = 0.45·0.70+0.15·0.8+0.15·0.67+0.15·0.75+0.10·0.6 = **0.71** →
  trust = 0.9·0.71 = **0.64** → **Likely**.
- **List-only claim** (tier 0): E=0.10, I=0, even with A=S=R=1 and coherence=1 →
  raw = 0.045+0.15+0+0.15+0.10 = **0.445** → trust ≤ **0.445** → **Claimed** (can never reach
  Likely — by design).
- **Evidence about another hospital** (same_facility=false): E forced to 0.10, I=0, badge =
  **Disputed** regardless of the numbers.

---

## 6. Coherence — "is this even one real place?" (0–1)

Computed per row (`features.py`), then refined with the LLM:

```
C_offline = clip01( state_factor × spread_factor × dispersion_factor )
coherence = clip01( C_offline × attribution_factor )
```

- **state_factor** — agreement among the 3 states (from coordinates, pincode, address):
  all agree → 1.0; two values that differ → 0.4; three values, two distinct → 0.6; three all
  distinct → 0.2.
- **spread_factor** — distance between the coordinates and the pincode centroid:
  < 50 km → 1.0; < 200 → 0.8; < 500 → 0.5; else 0.2.
- **dispersion_factor** — number of distinct source domains: ≤ 8 → 1.0, decreasing linearly to a
  floor of 0.6 at ≥ 25 domains (many domains = scraped from everywhere = suspicious).
- **attribution_factor** — once the LLM table is present, the fraction of a row's claims whose
  evidence is about *this* facility (`same_facility = true`), floored at 0.3. Pulls down rows whose
  evidence mostly describes other hospitals.

`merge_flag = coherence < 0.5` → "likely several facilities fused into one." The UI also shows a
human-readable **reason** (geo_state_conflict / coord_pincode_far / evidence_other_facility /
many_domains).

---

## 7. Dataset readiness & review-burden scores

Two complementary 0–100 scores (`profile.py`) — deliberately **split** so a high readiness number
can't hide a big review backlog (an earlier single score did exactly that).

**Dataset readiness** (higher = better; **currently 73.61 / 100**):
```
readiness = 100 × ( 0.25·coherent_share          (share with coherence ≥ 0.5)
                  + 0.20·evidence_coverage        (share of claims with tier ≥ 1)
                  + 0.20·non_disputed_claim_share
                  + 0.15·critical_field_completeness   (name, state, pincode, lat, lon, specialties)
                  + 0.10·unflagged_record_share
                  + 0.10·inverse_high_severity_issue_rate )
```

**Review burden** (higher = more work; **currently 43.33 / 100**):
```
review_burden = 100 × ( 0.40·flagged_record_share
                      + 0.30·high_severity_record_share
                      + 0.20·disputed_claim_share
                      + 0.10·no_evidence_claim_share )
```

> Talking point: *"~74/100 readiness says the cleaned data is usable for planning, but a 43/100
> review burden says there's real human work left — and ~69% of facilities have at least one issue.
> Two numbers, two different questions."*

---

## 8. Every dashboard KPI (current live values)

### Headline
| KPI | Value | Severity | Definition |
|---|---|---|---|
| **Dataset readiness** | **73.61 / 100** | good (≥70) | Planning usability (formula §7). |
| **Review burden** | **43.33 / 100** | warn | Human work remaining (formula §7). |
| **Facilities profiled** | **10,077** | — | Distinct facilities. |
| **Capability claims** | **~118k** | — | (facility, specialty) claims scored. |
| **Coherent facilities** | **77.71 %** | warn | Share with coherence ≥ 0.5. |

### Quality
| KPI | Value | Severity | Definition |
|---|---|---|---|
| **Likely merged records** | **2,249** | bad | Facilities with coherence < 0.5 (entity-resolution failures). |
| **Disputed claims** | **13.39 %** | warn | Claims whose evidence describes a different facility / contradictory geo. |
| **Corrupted dates** | **1** | good | "Last updated" date in the future. |
| **Schema-shifted rows** | **88** | bad | Column-misaligned ingestion rows. |
| **Mean coherence** | **72.59 / 100** | — | Average "is this one place?" score. |
| **Mean claim trust** | **40.79 / 100** | — | Average trust across all claims. |

### Completeness
| KPI | Value | Severity | Definition |
|---|---|---|---|
| **Claims w/o evidence** | **40.38 %** | warn | Tier-0 claims (asserted with no supporting text). |
| **Missing coordinates** | **124** | good | Records with no usable lat/lon. |

### Distributions shown on the Overview
- **Badges:** Claimed 45,505 · Likely 35,273 · Disputed 15,798 · Unsupported 14,145 · Verified 7,490.
- **Evidence tiers:** 0 → 47,733 · 1 → 23,093 · 2 → 35,651 · 3 → 11,734.
- **Confidence bands:** high 64,402 · med 51,541 · low 2,268.
- **Map:** flagged records by Indian state (top states: Maharashtra, Gujarat, Uttar Pradesh,
  Tamil Nadu, Karnataka).

---

## 9. The review queue & issue types

`issues.py` emits one row per **(facility, issue)** and ranks the queue by **leverage**.

**Issue types (12,488 total):**
| Issue | Severity | Count | What it means |
|---|---|---|---|
| `merged_record` | high | 2,245 | Coherence < 0.5 — several facilities fused. |
| `geo_conflict` | high | 1,346 | Location fields disagree / coords far from pincode. |
| `disputed_claims` | high/med | 1,574 + 2,399 | Claims whose evidence is about another facility (high if ≥ 3). |
| `sparse_evidence` | med | 2,114 | ≥ 60% of the facility's claims are tier-0. |
| `offtopic_source` | med | 2,685 | Real-estate/insurance/travel/marketplace domains feed the record. |
| `missing_geo` | med | 124 | No usable coordinates. |
| `future_date` | med | 1 | Corrupted "last updated" date. |

**Leverage (0–100)** = how much planning value a fix unlocks:
```
severity_weight: high = 3, med = 2, low = 1
raw_leverage   = (sum of the facility's issue severity-weights) × (1 + n_claims affected)
leverage       = min-max normalised to 0–100 across the queue
```
So **severe issues on facilities with many claims float to the top** — reviewers fix high-impact
records first.

**Reviewer decisions** (Accept / Reject / Needs-split / Fix-field / Defer) are tracked **per issue**
with a stable `issue_id`, so a record's status is **pending → partial → complete** as its issues are
decided (not all-or-nothing). Decisions are written to the native Lakebase `reviewer_decisions`
table and reflected in the queue immediately.

---

## 10. The AI assistant (right-side chat dock)

- An **OpenAI agent** (`gpt-4.1`, Responses API) with **two tools**:
  1. **`web_search`** (OpenAI hosted) — live external facts (clinical guidelines, definitions,
     standards). Shows source links.
  2. **`genie_query`** — calls a **Databricks Genie Space** built on our 5 tables; Genie turns the
     question into SQL, runs it on a SQL warehouse, and returns rows. The UI shows **the SQL Genie
     generated + the result table**, so answers are grounded and auditable.
- The agent decides which tool(s) to use. Example: *"do our dialysis facilities meet WHO norms?"*
  → Genie for our data + web_search for the WHO guideline.
- **Demo prompts that work well:**
  - *"Which states have the most flagged facilities?"* → Genie SQL + table.
  - *"How many claims are disputed vs verified?"* → Genie.
  - *"What does the WHO recommend about hand hygiene in hospitals?"* → web search + sources.

---

## 11. Lakebase (the data layer)

- The app is served from **Lakebase Autoscaling** (Databricks' managed Postgres) — low-latency
  reads for the dashboard + queue.
- **`reviewer_decisions` is a native Postgres table** the app writes to transactionally, so a
  reviewer's decision updates the queue status instantly (the OLTP story).
- Delta (Unity Catalog) remains the analytical **source of truth**; the 6 analytical tables are
  loaded into Lakebase for serving. (Snapshot/one-time copy for the demo.)
- The app authenticates to Postgres with short-lived OAuth tokens minted per connection (no
  long-lived passwords).

---

## 12. Key decisions & the "why" (great for judges)

| Decision | Why |
|---|---|
| **Score claims, not rows** | A planner needs to know if a facility *truly* offers a service; row-level "looks ok" misses fused records. |
| **Coherence gates trust** | If we can't tell it's one real place, none of its evidence is reliable — so it multiplies (not adds). |
| **Transparent rule-based score; LLM only for evidence extraction** | Judges/planners can audit *why* a score is what it is; the LLM does the hard NL reading (tier, citations, same-facility), not the verdict. |
| **Evidence tiers (0–3) + badge ceilings** | Ties the headline label to the strength of evidence; a list-only mention can't masquerade as "Verified". |
| **Two scores (readiness vs review burden)** | One number hid the backlog; splitting tells both "is it usable?" and "how much work is left?". |
| **Leverage = severity × reach** | Reviewer time is scarce — fix the records that mislead the most. |
| **Per-issue decision status** | A facility can have several problems; marking the whole record "done" after fixing one is wrong. |
| **Lakebase serving + native decisions** | Showcases low-latency Postgres serving *and* transactional write-back, the modern OLTP pattern on Databricks. |
| **OpenAI agent + Genie tool** | Lets a non-technical user ask the dataset (and the web) questions in plain English, grounded in real SQL. |
| **Direct load into Lakebase (vs reverse-ETL pipelines)** | Same serving result, faster/cheaper/deterministic for a one-time snapshot demo. |

---

## 13. Live demo script (click-by-click, ~4 minutes)

1. **Open the app** → land on **Overview**.
   - Point to the **readiness gauge (73.61)** and the **Review burden (43)** card: *"usable, but
     work remains."*
   - Point to the **badge chart** (most claims are Claimed/Likely; ~7.5k Verified, ~16k Disputed)
     and the **map** (flagged records cluster in Maharashtra/Gujarat/UP).
2. **Go to Review Queue.**
   - It's ranked by **leverage**. Click the top record (e.g. *KIMS Hospitals, Kurnool* — 50 claims,
     4 issues). Show **"Why it's flagged"** (merged_record, geo_conflict, …) and the **claims +
     evidence** with badges and citations.
   - **Make a decision** (e.g. *Needs split* on the merged_record issue) → the row's status flips
     to **partial** instantly (written to Lakebase).
3. **Use the chat dock (right).**
   - Ask *"Which states have the most flagged facilities?"* → show the **Genie SQL + table**.
   - Ask *"What does the WHO recommend about hand hygiene in hospitals?"* → show the **web-search**
     answer with sources.
4. **Close:** *"Everything you saw is served from Lakebase, scored by a transparent formula, and
   the assistant answers from our own data via Genie and from the web — so a planner can both
   trust the numbers and ask questions in plain English."*

---

## 14. Anticipated Q&A

- **"Is the score a black box / just the LLM?"** No. The score is a documented weighted formula
  (§5) with every constant in `config.py`. The LLM only extracts evidence (tier, citations,
  same-facility); the verdict is rule-based and auditable.
- **"Why is mean trust only ~41/100?"** Because ~40% of claims are tier-0 (no supporting text) and
  coherence gates everything — that's the *honest* signal that a lot of this scraped data is
  unsupported, which is the whole point.
- **"What stops a fabricated specialty from scoring high?"** The evidence weight is 0.45 and tier-0
  forces E=0.10 with I=0, so a list-only claim caps at "Claimed" (< 0.50). If the evidence is about
  a different hospital, it's "Disputed".
- **"How do you know it's actually merged records?"** Coherence combines three independent geo
  signals (coordinate-state vs pincode-state vs address-state), source dispersion, and LLM
  attribution — when they disagree, coherence drops below 0.5.
- **"Does the reviewer's work persist?"** Yes — decisions go to a transactional Lakebase table,
  tracked per issue (pending/partial/complete), ready for downstream re-ingestion.
- **"Could this scale / is it reproducible?"** The pipeline is deterministic (fixed "today",
  config-driven), the evidence step uses Databricks `ai_query` at scale, and serving is on managed
  Lakebase + a Databricks App.

---

## 15. Cheat sheet (numbers to remember)

- ~**10,077 facilities**, ~**118k claims**, **2,249 likely-merged**, **88 schema-shifted**.
- Trust = **coherence × (0.45·E + 0.15·A + 0.15·I + 0.15·S + 0.10·R)**.
- Evidence tiers → E: **0→0.10, 1→0.40, 2→0.70, 3→0.95**.
- Badges: **Verified ≥0.75, Likely ≥0.50, Claimed ≥0.25, else Unsupported**; Disputed overrides;
  tier caps the badge.
- Readiness **73.61** (usable) vs Review burden **43.33** (work left); **77.71%** coherent;
  **40.38%** tier-0; **13.39%** disputed.
- Leverage = **severity (3/2/1) × (1 + claims affected)**, 0–100.
- Stack: Python scoring → Delta → **Genie** + **Lakebase** → **Databricks App** (FastAPI + React) +
  **OpenAI** agent (web_search + Genie).

---

## 16. Where things live (for the presenter's awareness)

| Thing | Location |
|---|---|
| Scoring config (all constants) | `pipeline/src/config.py` |
| Cleaning | `pipeline/src/clean.py` |
| Coherence / A / S / R | `pipeline/src/features.py` |
| Trust / E / I / badges | `pipeline/src/heuristic.py` |
| KPIs / readiness | `pipeline/src/profile.py` |
| Issues / leverage / queue | `pipeline/src/issues.py` |
| LLM evidence (Databricks SQL) | `databricks/facility_claim_evidence.sql` |
| App API | `app/app.py`, `app/backend.py`, `app/lakebase_backend.py` |
| AI agent + Genie tool | `app/agent.py`, `app/genie_tool.py` |
| Frontend | `app/frontend/src` |
| Deploy / setup runbooks | `DEPLOY.md`, `databricks/genie_space_setup.md`, `databricks/lakebase_setup.md` |
| Live app | https://data-readiness-desk-7474645282975118.aws.databricksapps.com |
