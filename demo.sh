#!/usr/bin/env bash
# Public demo. The team keys are public on purpose.
set -euo pipefail
export DEMO_MODE=true AGENT_DEMO=true WORKSPACES=true GUESTS=no SQLITE_PATH=/tmp/workspaces.db ADMIN_KEY=demo-admin TEAM_SEARCH_KEY=demo-search TEAM_SUPPORT_KEY=demo-support TEAM_VISITOR_KEY=demo-visitor
export SIMULATOR_URL=http://127.0.0.1:9000 SIM_RESET_S=120 SIM_CHARACTERS=true REDIS_URL=redis://127.0.0.1:6379
export SIM_ALPHA_URL=$SIMULATOR_URL/alpha SIM_BETA_URL=$SIMULATOR_URL/beta SIM_GAMMA_URL=$SIMULATOR_URL/gamma
# Google may send people back only to these addresses. Google sign-in also needs GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET.
export PUBLIC_URL=${PUBLIC_URL:-https://llm-gateway-lac.vercel.app,https://llm-gateway-demo-vu6u.onrender.com,http://localhost:8000}
export GATEWAY_CONFIG=config.demo.yaml   # set GEMINI_API_KEY in the hosting dashboard for real answers
redis-server --bind 127.0.0.1 --save "" --maxmemory 64mb --maxmemory-policy volatile-lru --loglevel warning &
python -m uvicorn simulator.app:app --port 9000 --no-access-log --log-level warning --timeout-keep-alive 75 &
python -m uvicorn --factory gateway.main:create_app --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log --timeout-keep-alive 75 &
wait -n   # if any part stops, stop the container so that it is restarted
exit 1
