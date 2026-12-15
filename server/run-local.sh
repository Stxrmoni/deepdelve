#!/bin/sh
# Run the leaderboard server locally for development, on port 8091,
# with its own data folder (server/pb_data, not committed).
set -e
cd "$(dirname "$0")"
PB="${DEEPDELVE_POCKETBASE:-$(command -v pocketbase || echo "$HOME/pocketbase/pocketbase")}"
exec "$PB" serve --http=127.0.0.1:8091 --dir=pb_data --migrationsDir=pb_migrations "$@"
