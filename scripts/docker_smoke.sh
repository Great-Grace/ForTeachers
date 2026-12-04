#!/usr/bin/env bash
# End-to-end check of the packaged program, free of charge: build the image, start it, and let the replay worker
# (recorded answers, no model) write the example worksheet's drafts. Needs Docker and about 6 GB of free disk.
#   bash scripts/docker_smoke.sh          build, run, check, stop
#   KEEP=1 bash scripts/docker_smoke.sh   leave the server running afterwards
set -euo pipefail
cd "$(dirname "$0")/.."

export FORTEACHERS_PORT=${FORTEACHERS_PORT:-8039}
export FORTEACHERS_URL=http://127.0.0.1:$FORTEACHERS_PORT
export FT_BUILD=1 FT_NO_OPEN=1
export COMPOSE_PROJECT_NAME=forteachers-smoke

finish() {
  [ -n "${WORKER:-}" ] && kill "$WORKER" 2>/dev/null || true
  [ "${KEEP:-0}" = 1 ] || docker compose down >/dev/null 2>&1 || true
}
trap finish EXIT

./ft server
python3 agent/worker.py run --backend replay &
WORKER=$!
python3 scripts/smoke_client.py "$FORTEACHERS_URL"
printf '\nDOCKER SMOKE PASSED\n'
