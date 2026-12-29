#!/bin/bash
set -euo pipefail

PORT="${PORT:-8000}"
WEB_CONCURRENCY="${WEB_CONCURRENCY:-2}"
# Proxy headers are only honoured from a trusted peer. A wildcard here lets any
# direct client choose its own address with X-Forwarded-For, which defeats the
# per-IP rate limit. Deployments behind another proxy must set this explicitly.
FORWARDED_ALLOW_IPS="${FORWARDED_ALLOW_IPS:-127.0.0.1,172.16.0.0/12}"

if [[ "${RUN_MIGRATIONS:-true}" == "true" ]]; then
    alembic upgrade head
fi

exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "$PORT" \
    --workers "$WEB_CONCURRENCY" \
    --proxy-headers \
    --forwarded-allow-ips "$FORWARDED_ALLOW_IPS"
