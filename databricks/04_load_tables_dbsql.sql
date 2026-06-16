-- ============================================================================
-- 04 · Load the Delta tables using ONLY a SQL warehouse (no cluster/notebook)
--
-- This is the serverless-friendly alternative to notebooks 01_setup_catalog +
-- 02_load_tables. Run it on a SQL warehouse in three moves:
--
--   1) Run PART A   (creates catalog / schema / volume)
--   2) Upload the 6 CSVs into the volume:   bash app/upload_data.sh
--   3) Run PART B   (builds the Delta tables from the staged CSVs)
--
-- Catalog/schema/volume default to data_readiness / desk / raw — edit below if
-- you use different names (and keep the app's DB_CATALOG/DB_SCHEMA in sync).
-- ============================================================================

-- ───────────────────────── PART A — catalog / schema / volume ──────────────
CREATE CATALOG IF NOT EXISTS data_readiness;
CREATE SCHEMA  IF NOT EXISTS data_readiness.desk;
CREATE VOLUME  IF NOT EXISTS data_readiness.desk.raw;

-- >>> STOP HERE. Upload the CSVs, then run PART B. <<<
--     bash app/upload_data.sh
--     (copies the 6 files to dbfs:/Volumes/data_readiness/desk/raw/)


-- ───────────────────────── PART B — build the Delta tables ─────────────────
-- read_files infers the schema; multiLine + escape handle the JSON-list cells
-- (citations, issue_types, source lists) in claims/facilities.

CREATE OR REPLACE TABLE data_readiness.desk.readiness_summary AS
  SELECT * FROM read_files('/Volumes/data_readiness/desk/raw/readiness_summary.csv',
    format => 'csv', header => true, inferSchema => true, multiLine => true, escape => '"');

CREATE OR REPLACE TABLE data_readiness.desk.column_profile AS
  SELECT * FROM read_files('/Volumes/data_readiness/desk/raw/column_profile.csv',
    format => 'csv', header => true, inferSchema => true, multiLine => true, escape => '"');

CREATE OR REPLACE TABLE data_readiness.desk.review_queue AS
  SELECT * FROM read_files('/Volumes/data_readiness/desk/raw/review_queue.csv',
    format => 'csv', header => true, inferSchema => true, multiLine => true, escape => '"');

CREATE OR REPLACE TABLE data_readiness.desk.facility_issues AS
  SELECT * FROM read_files('/Volumes/data_readiness/desk/raw/facility_issues.csv',
    format => 'csv', header => true, inferSchema => true, multiLine => true, escape => '"');

CREATE OR REPLACE TABLE data_readiness.desk.claims AS
  SELECT * FROM read_files('/Volumes/data_readiness/desk/raw/claims.csv',
    format => 'csv', header => true, inferSchema => true, multiLine => true, escape => '"');

-- the app's `facilities` table comes from the cleaned export
CREATE OR REPLACE TABLE data_readiness.desk.facilities AS
  SELECT * FROM read_files('/Volumes/data_readiness/desk/raw/facilities_clean.csv',
    format => 'csv', header => true, inferSchema => true, multiLine => true, escape => '"');

-- ───────────────────────── sanity check ────────────────────────────────────
SELECT 'readiness_summary' AS tbl, count(*) AS rows FROM data_readiness.desk.readiness_summary
UNION ALL SELECT 'column_profile',  count(*) FROM data_readiness.desk.column_profile
UNION ALL SELECT 'review_queue',    count(*) FROM data_readiness.desk.review_queue
UNION ALL SELECT 'facility_issues', count(*) FROM data_readiness.desk.facility_issues
UNION ALL SELECT 'claims',          count(*) FROM data_readiness.desk.claims
UNION ALL SELECT 'facilities',      count(*) FROM data_readiness.desk.facilities
ORDER BY tbl;
