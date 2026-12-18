#!/bin/sh
# NemesisX control-plane container entrypoint:
#   1. wait for PostgreSQL and apply Alembic migrations (idempotent)
#   2. start FastAPI (uvicorn) with the embedded RunnerControlService gRPC
set -eu

cd /app

echo "[nemesisx] applying database migrations (alembic upgrade head)..."
attempt=1
until alembic upgrade head; do
  if [ "$attempt" -ge 30 ]; then
    echo "[nemesisx] alembic upgrade head failed after ${attempt} attempts" >&2
    exit 1
  fi
  attempt=$((attempt + 1))
  sleep 2
done
echo "[nemesisx] migrations up to date"

echo "[nemesisx] starting control plane on 0.0.0.0:${PORT:-8000} (GRPC_EMBED_ENABLED=${GRPC_EMBED_ENABLED:-true})"
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${PORT:-8000}" \
  --proxy-headers \
  --forwarded-allow-ips='*'
