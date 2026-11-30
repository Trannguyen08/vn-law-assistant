#!/usr/bin/env bash
set -e

if [ ! -f .env ]; then
  cp .env.example .env
fi

echo "=== Khởi động Backend (http://localhost:8000) ==="
(cd backend && (./.venv/Scripts/uvicorn app.main:app --reload --port 8000 2>/dev/null || ./.venv/bin/uvicorn app.main:app --reload --port 8000)) &
BACK_PID=$!

echo "=== Khởi động Frontend (http://localhost:5173) ==="
(cd frontend && npm run dev) &
FRONT_PID=$!

trap "kill $BACK_PID $FRONT_PID 2>/dev/null" EXIT
wait
