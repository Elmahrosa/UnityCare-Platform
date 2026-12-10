#!/bin/bash
set -euo pipefail

PORT="${PORT:-8000}"
WEB_CONCURRENCY="${WEB_CONCURRENCY:-2}"
FORWARDED_ALLOW_IPS="${FORWARDED_ALLOW_IPS:-*}"

if [[ "${RUN_MIGRATIONS:-true}" == "true" ]]; then
    alembic upgrade head
fi

exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "$PORT" \
    --workers "$WEB_CONCURRENCY" \
    --proxy-headers \
    --forwarded-allow-ips "$FORWARDED_ALLOW_IPS"
