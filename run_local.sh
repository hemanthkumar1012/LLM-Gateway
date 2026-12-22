#!/usr/bin/env bash
# Runs the demo without Docker. Needs Python 3.11+, Node 22 and a Redis at REDIS_URL (default localhost:6379).
set -euo pipefail
cd "$(dirname "$0")"
[ -f .env ] || cp .env.example .env
set -a; . ./.env; set +a
[ -d web/dist ] || (cd web && npm ci && npm run build)
export SIMULATOR_URL=http://127.0.0.1:9000 SIM_CHARACTERS=true
export SIM_ALPHA_URL=$SIMULATOR_URL/alpha SIM_BETA_URL=$SIMULATOR_URL/beta SIM_GAMMA_URL=$SIMULATOR_URL/gamma
python3 -m uvicorn simulator.app:app --port 9000 --no-access-log --log-level warning &
trap 'kill $!' EXIT
python3 -m uvicorn --factory gateway.main:create_app --port "${PORT:-8000}" --no-access-log --timeout-keep-alive 75
