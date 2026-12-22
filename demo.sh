#!/usr/bin/env bash
# Public demo: simulated providers only. The keys are shown on the page on purpose.
set -euo pipefail
export DEMO_MODE=true AGENT_DEMO=true ADMIN_KEY=demo-admin TEAM_SEARCH_KEY=demo-search TEAM_SUPPORT_KEY=demo-support
export SIMULATOR_URL=http://127.0.0.1:9000 SIM_RESET_S=120 REDIS_URL=redis://127.0.0.1:6379
export SIM_ALPHA_URL=$SIMULATOR_URL/alpha SIM_BETA_URL=$SIMULATOR_URL/beta SIM_GAMMA_URL=$SIMULATOR_URL/gamma
unset GEMINI_API_KEY OPENAI_API_KEY ANTHROPIC_API_KEY OLLAMA_URL
redis-server --bind 127.0.0.1 --save "" --maxmemory 64mb --maxmemory-policy volatile-lru --loglevel warning &
python -m uvicorn simulator.app:app --port 9000 --no-access-log --log-level warning --timeout-keep-alive 75 &
python -m uvicorn --factory gateway.main:create_app --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log --timeout-keep-alive 75 &
wait -n   # if any part stops, stop the container so that it is restarted
exit 1
