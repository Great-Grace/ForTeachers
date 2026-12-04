#!/usr/bin/env bash
# Use-case E2E: builds the frontend, then drives every use case in e2e/uc/ in headless Chrome against offline
# servers (the real app with a deterministic generator; no model calls, no cost). Catalog: docs/product/USE_CASES.md.
# Arguments go to e2e/run.mjs (--only UC-F, --all-screens, --workers N, --headed, --keep). Exit 1 on any failure.
set -euo pipefail
cd "$(dirname "$0")/.."
./node_modules/.bin/vite build --logLevel warn
exec node e2e/run.mjs "$@"
