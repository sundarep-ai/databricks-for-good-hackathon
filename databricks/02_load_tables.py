# Databricks notebook source
# MAGIC %md
# MAGIC # Data Readiness Desk — 02 · Load Delta tables
# MAGIC
# MAGIC Reads the six CSV exports staged in the volume and writes the Delta tables
# MAGIC the Review Desk app queries, then creates the empty **`reviewer_decisions`**
# MAGIC table that persists human review decisions for downstream use.
# MAGIC
# MAGIC | Delta table | Source CSV | Produced by |
# MAGIC |---|---|---|
# MAGIC | `readiness_summary` | `readiness_summary.csv` | `python -m src.profile` |
# MAGIC | `column_profile`    | `column_profile.csv`    | `python -m src.profile` |
# MAGIC | `review_queue`      | `review_queue.csv`      | `python -m src.issues` |
# MAGIC | `facility_issues`   | `facility_issues.csv`   | `python -m src.issues` |
# MAGIC | `claims`            | `claims.csv`            | `python -m src.run` |
# MAGIC | `facilities`        | `facilities_clean.csv`  | `python -m src.run` |
# MAGIC | `reviewer_decisions`| — (created empty)       | this notebook |

# COMMAND ----------

CATALOG = "data_readiness"
SCHEMA  = "desk"
VOLUME  = "raw"

spark.sql(f"USE {CATALOG}.{SCHEMA}")
VOL = f"/Volumes/{CATALOG}/{SCHEMA}/{VOLUME}"
print(f"Loading from {VOL}")

# COMMAND ----------
# MAGIC %md ### Helper — robust CSV reader (handles JSON-list cells in claims/issues)

# COMMAND ----------

def load_csv(filename: str):
    return (spark.read
            .option("header", True)
            .option("inferSchema", True)
            .option("multiLine", True)
            .option("escape", '"')
            .csv(f"{VOL}/{filename}"))

def write_table(df, name: str):
    (df.write.format("delta").mode("overwrite")
       .option("overwriteSchema", "true").saveAsTable(name))
    print(f"✓ {CATALOG}.{SCHEMA}.{name}: {df.count():,} rows")

# COMMAND ----------
# MAGIC %md ### 1 · Readiness summary + column profile (dataset-level KPIs)

# COMMAND ----------

write_table(load_csv("readiness_summary.csv"), "readiness_summary")
write_table(load_csv("column_profile.csv"),    "column_profile")

# COMMAND ----------
# MAGIC %md ### 2 · Review queue + per-issue detail (the flagged-record work list)

# COMMAND ----------

write_table(load_csv("review_queue.csv"),    "review_queue")
write_table(load_csv("facility_issues.csv"), "facility_issues")

# COMMAND ----------
# MAGIC %md ### 3 · Claims + facilities (drill-down evidence for the detail panel)

# COMMAND ----------

write_table(load_csv("claims.csv"),           "claims")
write_table(load_csv("facilities_clean.csv"), "facilities")

# COMMAND ----------
# MAGIC %md
# MAGIC ### 4 · reviewer_decisions — persisted human decisions (downstream-ready)
# MAGIC
# MAGIC Append-only log. The app inserts one row per decision; "current decision"
# MAGIC for a record is the latest `decided_at`. Created only if absent so decisions
# MAGIC survive re-runs of this notebook.

# COMMAND ----------

spark.sql(f"""
CREATE TABLE IF NOT EXISTS reviewer_decisions (
    decision_id    STRING,
    unique_id      STRING,
    facility_name  STRING,
    issue_id       STRING,   -- stable per-(facility,issue) id; NULL = whole-record decision
    issue_type     STRING,
    decision       STRING,   -- accept | reject | needs_split | fix_field | defer
    note           STRING,
    reviewer       STRING,
    decided_at     TIMESTAMP
) USING DELTA
COMMENT 'Human review decisions from the Data Readiness Desk app (downstream-ready).'
""")
# Idempotent migration for tables created before issue_id existed.
cols = {f.name for f in spark.table("reviewer_decisions").schema}
if "issue_id" not in cols:
    spark.sql("ALTER TABLE reviewer_decisions ADD COLUMNS (issue_id STRING)")
    print("  → added issue_id column to existing reviewer_decisions")
print(f"✓ {CATALOG}.{SCHEMA}.reviewer_decisions ready (append-only, per-issue)")

# COMMAND ----------
# MAGIC %md ### Sanity checks

# COMMAND ----------

display(spark.sql("SELECT metric, label, value, unit, severity FROM readiness_summary ORDER BY metric"))

# COMMAND ----------

display(spark.sql("""
    SELECT issue_type, COUNT(*) AS n, ROUND(AVG(n_claims_affected),1) AS avg_reach
    FROM facility_issues GROUP BY issue_type ORDER BY n DESC
"""))

# COMMAND ----------

display(spark.sql("""
    SELECT name, state, primary_issue, n_claims, n_disputed, coherence, leverage
    FROM review_queue ORDER BY leverage DESC LIMIT 15
"""))

# COMMAND ----------

print("All tables loaded. Point the app's DB_CATALOG/DB_SCHEMA at "
      f"{CATALOG}/{SCHEMA} and deploy.")
