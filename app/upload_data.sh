#!/usr/bin/env bash
# Upload the generated pipeline tables into the Unity Catalog volume that
# notebook 02_load_tables reads from. Run after generating the tables
# (see final/README.md → "Reproduce the data tables").
#
# Requires a valid Databricks CLI session:  databricks auth login --profile DEFAULT
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_DIR="${READINESS_DATA_DIR:-$HERE/../pipeline/out}"

CATALOG="${DB_CATALOG:-data_readiness}"
SCHEMA="${DB_SCHEMA:-desk}"
VOLUME="${DB_VOLUME:-raw}"
PROFILE="${DATABRICKS_PROFILE:-DEFAULT}"
DEST="dbfs:/Volumes/${CATALOG}/${SCHEMA}/${VOLUME}"

FILES=(readiness_summary column_profile review_queue facility_issues claims facilities_clean)

echo "Uploading from ${OUT_DIR} -> ${DEST} (profile ${PROFILE})"
for f in "${FILES[@]}"; do
  echo "  → ${f}.csv"
  databricks fs cp "${OUT_DIR}/${f}.csv" "${DEST}/${f}.csv" --overwrite --profile "${PROFILE}"
done
echo "Done. Now run databricks/02_load_tables in the workspace."
