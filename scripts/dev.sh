#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

command -v uv >/dev/null 2>&1 || { echo "uv is required" >&2; exit 1; }
command -v node >/dev/null 2>&1 || { echo "Node.js is required" >&2; exit 1; }
command -v npm >/dev/null 2>&1 || { echo "npm is required" >&2; exit 1; }

uv sync --frozen
npm ci --no-audit --no-fund

export APP_ENV=development
export ALLOW_DEMO_AUTH=true
export PAYMENT_MODE=simulator
export DATABASE_PATH="${DATABASE_PATH:-data/dev.sqlite3}"
export FRONTEND_DIST=

backend_pid=""
frontend_pid=""
cleanup() {
  if [[ -n "$backend_pid" ]]; then kill "$backend_pid" 2>/dev/null || true; fi
  if [[ -n "$frontend_pid" ]]; then kill "$frontend_pid" 2>/dev/null || true; fi
}
trap cleanup EXIT INT TERM

uv run uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 &
backend_pid=$!
npm run dev -- --port 5173 &
frontend_pid=$!

printf '%s\n' 'Mini Market is starting on http://127.0.0.1:5173 (loopback only).'
wait -n "$backend_pid" "$frontend_pid"
