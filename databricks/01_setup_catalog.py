# Databricks notebook source
# MAGIC %md
# MAGIC # Data Readiness Desk — 01 · Catalog / Schema / Volume setup
# MAGIC
# MAGIC Creates the Unity Catalog objects the Review Desk app reads from, **if they
# MAGIC don't already exist**. Run this once before loading the tables (notebook 02).
# MAGIC
# MAGIC | Object | Name |
# MAGIC |---|---|
# MAGIC | Catalog | `data_readiness` |
# MAGIC | Schema  | `data_readiness.desk` |
# MAGIC | Volume  | `data_readiness.desk.raw` (staging area for the CSV exports) |
# MAGIC
# MAGIC > **Privileges:** `CREATE CATALOG` requires the metastore-admin (or
# MAGIC > `CREATE CATALOG`) privilege. If that fails, change `CATALOG` below to an
# MAGIC > existing catalog you can write to — the app only needs the **schema** to
# MAGIC > exist, the catalog name is fully configurable via the app's `DB_CATALOG`
# MAGIC > env var.

# COMMAND ----------

CATALOG = "data_readiness"
SCHEMA  = "desk"
VOLUME  = "raw"

# COMMAND ----------
# MAGIC %md ### Catalog

# COMMAND ----------

try:
    spark.sql(f"CREATE CATALOG IF NOT EXISTS {CATALOG}")
    print(f"✓ catalog {CATALOG} ready")
except Exception as e:
    print(f"✗ could not create catalog {CATALOG}: {e}")
    print("  → set CATALOG to an existing catalog you can write to, then re-run.")
    raise

# COMMAND ----------
# MAGIC %md ### Schema

# COMMAND ----------

spark.sql(f"CREATE SCHEMA IF NOT EXISTS {CATALOG}.{SCHEMA}")
spark.sql(f"USE {CATALOG}.{SCHEMA}")
print(f"✓ schema {CATALOG}.{SCHEMA} ready")

# COMMAND ----------
# MAGIC %md ### Volume (staging for the CSV exports from the local pipeline)

# COMMAND ----------

spark.sql(f"CREATE VOLUME IF NOT EXISTS {CATALOG}.{SCHEMA}.{VOLUME}")
VOLUME_PATH = f"/Volumes/{CATALOG}/{SCHEMA}/{VOLUME}"
print(f"✓ volume ready at {VOLUME_PATH}")

# COMMAND ----------
# MAGIC %md
# MAGIC ### Next steps
# MAGIC
# MAGIC 1. Upload the six CSV exports into the volume above. From your laptop:
# MAGIC    ```bash
# MAGIC    databricks auth login --profile DEFAULT      # if the token expired
# MAGIC    # from final/, after running the pipeline (see README "Reproduce the data tables"):
# MAGIC    for f in readiness_summary column_profile review_queue facility_issues claims facilities_clean; do
# MAGIC      databricks fs cp "pipeline/out/$f.csv" \
# MAGIC        "dbfs:/Volumes/data_readiness/desk/raw/$f.csv" --overwrite
# MAGIC    done
# MAGIC    ```
# MAGIC    (a ready-made `final/app/upload_data.sh` does this for you.)
# MAGIC 2. Run **`02_load_tables`** to build the Delta tables + the empty
# MAGIC    `reviewer_decisions` table.

# COMMAND ----------

print("Setup complete. Volume path:", VOLUME_PATH)
