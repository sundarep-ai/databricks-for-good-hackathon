# Data Readiness Desk

## Inspiration

We were handed ~10,000 Indian healthcare facilities that had been **scraped from the web and
stitched together by an LLM** — and the data was quietly dangerous. Because dozens of unrelated
pages feed each row, the dominant failure isn't a typo; it's **over-clustering**: a single
"facility" is often *several different real hospitals fused into one record*, with contradictory
locations and capabilities borrowed from other places. A health planner trusting these rows would
send dialysis machines and ICU beds to the wrong towns. We wanted to answer one question fast and
defensibly: **which records are wrong, how wrong, and which ones matter most to fix?**

## What it does

The **Data Readiness Desk** scores every *claim* a facility makes — "does this hospital truly do
nephrology / oncology / emergency care?" — flags the records that would mislead a planner, ranks
them by impact, and routes them to a human reviewer. It ships with a dashboard, a leverage-ranked
review queue with persisted decisions, and an **AI assistant** that answers questions about the
data (via Databricks Genie) and the world (via web search).

## How we built it

The core insight: **the unit of trust is a `(facility, specialty)` claim, not the row**, and a
*"is this even one real place?"* **coherence** score gates everything.

$$
\text{trust}(f,c) \;=\; \underbrace{\text{coherence}(f)}_{\text{gate}}\;\times\;
\big(0.45\,E + 0.15\,A + 0.15\,I + 0.15\,S + 0.10\,R\big)
$$

where $E$ is evidence strength (graded into tiers $0\!\to\!0.10,\,1\!\to\!0.40,\,2\!\to\!0.70,\,
3\!\to\!0.95$), $A$ source authority, $I$ independent corroboration, $S$ spatial/state consistency,
and $R$ recency with exponential decay $R = e^{-\,\text{age}/5}$. Coherence itself is a product of
independent geo and provenance signals:

$$
\text{coherence} \;=\; \mathrm{clip}_{[0,1]}\!\big(\text{state}_f \times \text{spread}_f \times
\text{dispersion}_f \times \text{attribution}_f\big)
$$

so when the state implied by the coordinates, the pincode, and the address disagree — or the
evidence describes a different hospital — coherence collapses below $0.5$ and drags down every
claim on that row.

**The build, end to end:** a deterministic Python pipeline (`pandas`/`numpy`) cleans and validates
the data and computes the scores; a Databricks `ai_query` step (Claude) extracts the *evidence*
(tier, verbatim citations, and a crucial `same_facility` flag) while the **scoring stays a
transparent, auditable formula** — every weight lives in one config file. Outputs land as Delta
tables in Unity Catalog, feed a **Genie Space** (natural-language → SQL), and are served from
**Lakebase Autoscaling** (managed Postgres) to a **Databricks App** (FastAPI + React). Reviewer
decisions are written back **transactionally** to a native Lakebase table. The assistant is an
**OpenAI `gpt-4.1` agent** with two tools — a hosted `web_search` and a custom `genie_query` that
runs SQL against our tables and shows its work.

## Challenges we ran into

- **Diagnosing a black-box-y score.** Our first instinct was to let the LLM judge claims outright.
  We pulled back: the LLM extracts evidence, but a documented weighted formula makes the verdict —
  so judges and planners can audit *why* a score is what it is.
- **Tier-0 claims masquerading as "Likely."** A specialty mentioned only in a list (no evidence)
  could accumulate "corroboration" just from repetition. We gated $I=0$ when $\text{tier}=0$, which
  mathematically caps such claims below the "Likely" threshold, and added evidence-aware **badge
  ceilings**.
- **A KPI that was always zero.** Future-date detection masked corrupt dates *and then counted
  from the masked column* — so it found nothing. We split raw vs cleaned dates to make it real.
- **Lakebase: Provisioned → Autoscaling.** Provisioned instances were disabled in our workspace,
  so mid-build we re-targeted the backend from the `w.database` API to the newer **Autoscaling**
  model (`w.postgres`, projects/branches/endpoints, OAuth-token connection pooling).
- **Postgres dialect bite.** `ROUND(double precision, n)` is valid in Spark SQL but **doesn't exist
  in Postgres** — it surfaced only on the map query after deploy. One `::numeric` cast fixed it.
- **A dozen smaller papercuts:** duplicate primary keys blocking synced tables (deduped to one row
  per facility / per claim), the Databricks Apps OAuth proxy returning `401` to programmatic tokens
  (so verification is browser-only), and Git Bash mangling `/Workspace` paths during `databricks
  sync` (`MSYS_NO_PATHCONV=1`).

## What we learned

- **Choosing the right unit of analysis is most of the battle.** Scoring *claims* instead of rows,
  and letting **coherence multiply rather than add**, turned a vague "data looks sketchy" into a
  precise, explainable signal.
- **Use LLMs where they're strong (reading messy text) and keep the math transparent.** The hybrid
  beat both a pure-LLM judge and a pure-lexical one.
- **Two honest numbers beat one flattering one** — a "readiness" score (is it usable?) *and* a
  "review burden" score (how much work is left?).
- **The modern Databricks data-app stack** — Unity Catalog + Genie + Lakebase + Apps — and how to
  wire an external **OpenAI agent** to **Genie** as a grounded, SQL-backed tool.

## What's next

Reverse-ETL synced tables for continuous refresh, field-level correction capture in the reviewer
flow, and feeding accepted decisions back into the source as a closed quality loop.
