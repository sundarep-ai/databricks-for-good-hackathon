#!/usr/bin/env bash
# Build the frontend, sync the app source to the workspace, and (re)deploy the
# Databricks App. Run AFTER the app exists (`databricks apps create ...`) and its
# resources (sql-warehouse, database, secret) + env in app.yaml are configured.
#
#   APP_NAME=data-readiness-desk DATABRICKS_PROFILE=DEFAULT bash app/deploy.sh
#
set -euo pipefail

APP_NAME="${APP_NAME:-data-readiness-desk}"
PROFILE="${DATABRICKS_PROFILE:-DEFAULT}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"   # the app/ dir

# Workspace destination for the source (override with WS_DST=...).
WS_DST="${WS_DST:-}"
if [ -z "$WS_DST" ]; then
  ME="$(databricks current-user me -o json --profile "$PROFILE" \
        | grep -o '"userName"[^,]*' | head -1 | sed 's/.*: *"//; s/"$//')"
  WS_DST="/Workspace/Users/${ME}/${APP_NAME}"
fi

echo "1/3  Building frontend (npm run build → frontend/dist)…"
( cd "$HERE/frontend" && npm install --silent && npm run build )

echo "2/3  Syncing source → ${WS_DST}"
databricks sync "$HERE" "$WS_DST" --full --profile "$PROFILE"

echo "3/3  Deploying app '${APP_NAME}'…"
databricks apps deploy "$APP_NAME" --source-code-path "$WS_DST" --profile "$PROFILE"

echo "Done. App status / URL:"
databricks apps get "$APP_NAME" -o json --profile "$PROFILE" | grep -E '"(name|url|compute_status|app_status)"' || true
