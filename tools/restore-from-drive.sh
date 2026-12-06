#!/usr/bin/env bash
# Applies the backup chosen on the dashboard's first screen ("Restore from Google Drive").
# Stops the app, restores as the database owner, re-runs the migrations (the backup may be from an older version),
# and starts everything again.
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose stop api worker backup
docker compose run --rm restore
docker compose run --rm migrate
docker compose up -d
echo "Done. Open the dashboard and sign in with your old PIN. Gmail may need reconnecting (Data page)."
