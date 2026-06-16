"""One-time direct load of the 6 analytical tables into Lakebase (Autoscaling).

Reads the pipeline CSVs and writes them as Postgres tables the app serves from —
a fast, no-pipeline alternative to reverse-ETL synced tables (Snapshot-equivalent).
`reviewer_decisions` is a separate native table and is NOT touched here.

    cd app && LAKEBASE_ENDPOINT=projects/readiness-pg/branches/production/endpoints/primary \
        ../hack/Scripts/python.exe load_lakebase.py
"""
import os
import pandas as pd
from sqlalchemy import create_engine, event
from databricks.sdk import WorkspaceClient

ENDPOINT = os.environ.get("LAKEBASE_ENDPOINT",
                          "projects/readiness-pg/branches/production/endpoints/primary")
DBNAME = os.environ.get("LAKEBASE_DATABASE_NAME", "databricks_postgres")
SCHEMA = os.environ.get("LAKEBASE_SCHEMA", "public")
OUT = os.environ.get("READINESS_DATA_DIR",
                     os.path.join(os.path.dirname(__file__), "..", "pipeline", "out"))

# (postgres table, source csv, dedup: (keys, order_desc_col|None))
LOADS = [
    ("readiness_summary", "readiness_summary.csv", None),
    ("column_profile",    "column_profile.csv",    None),
    ("review_queue",      "review_queue.csv",      None),
    ("facility_issues",   "facility_issues.csv",   None),
    ("claims",            "claims.csv",            (["unique_id", "specialty"], "trust")),
    ("facilities",        "facilities_clean.csv",  (["unique_id"], None)),
]
INDEX_COLS = {"claims": "unique_id", "facilities": "unique_id",
              "review_queue": "unique_id", "facility_issues": "unique_id"}


def _engine():
    w = WorkspaceClient()
    host = w.postgres.get_endpoint(name=ENDPOINT).status.hosts.host
    user = os.environ.get("PGUSER") or w.current_user.me().user_name
    eng = create_engine(f"postgresql+psycopg://{user}@{host}:5432/{DBNAME}",
                        connect_args={"sslmode": "require"})

    @event.listens_for(eng, "do_connect")
    def _inject_token(dialect, rec, cargs, cparams):
        cparams["password"] = w.postgres.generate_database_credential(endpoint=ENDPOINT).token

    return eng


def main():
    eng = _engine()
    print(f"loading -> {DBNAME}.{SCHEMA} on {ENDPOINT}")
    for tname, fname, dedup in LOADS:
        df = pd.read_csv(os.path.join(OUT, fname), low_memory=False)
        if dedup:
            keys, order = dedup
            if order:
                df = df.sort_values(order, ascending=False)
            df = df.drop_duplicates(keys)
        chunk = min(1000, max(1, 50000 // max(1, len(df.columns))))
        df.to_sql(tname, eng, schema=SCHEMA, if_exists="replace", index=False,
                  method="multi", chunksize=chunk)
        print(f"  {tname:18} {len(df):>7} rows  ({len(df.columns)} cols)")
    with eng.begin() as conn:
        for t, col in INDEX_COLS.items():
            conn.exec_driver_sql(
                f'CREATE INDEX IF NOT EXISTS idx_{t}_{col} ON {SCHEMA}.{t}("{col}")')
    eng.dispose()
    print("done.")


if __name__ == "__main__":
    main()
