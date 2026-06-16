-- ============================================================================
-- 03 · Lakebase native reviewer_decisions table  (Postgres / run IN Lakebase)
--
-- The six analytical tables (review_queue, facility_issues, claims, facilities,
-- readiness_summary, column_profile) come into Lakebase as READ-ONLY *synced
-- tables* (reverse ETL from the Delta source of truth — set those up in the UI).
--
-- reviewer_decisions is different: the app WRITES to it, so it must be a native
-- (writable) Postgres table, not a synced one. Create it once here.
--
-- How to run: open the Lakebase instance in the Databricks SQL editor (or psql),
-- select the database (default `databricks_postgres`) and the schema you used
-- for the synced tables, then execute. Keep it in the SAME schema as the synced
-- tables and pass that schema to the app as LAKEBASE_SCHEMA (default: public).
-- ============================================================================

CREATE TABLE IF NOT EXISTS public.reviewer_decisions (
    decision_id   text PRIMARY KEY,
    unique_id     text NOT NULL,
    facility_name text,
    issue_id      text,        -- stable per-(facility,issue) id; NULL = whole-record decision
    issue_type    text,
    decision      text NOT NULL,   -- accept | reject | needs_split | fix_field | defer
    note          text,
    reviewer      text,
    decided_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_reviewer_decisions_unique_id
    ON public.reviewer_decisions (unique_id);
CREATE INDEX IF NOT EXISTS idx_reviewer_decisions_decided_at
    ON public.reviewer_decisions (decided_at DESC);
