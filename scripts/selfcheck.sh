#!/usr/bin/env bash
# NemesisX self-check (run from the repository root).
# Usage: bash scripts/selfcheck.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

section() { printf '\n===== %s =====\n' "$1"; }
compose() { docker compose -f deploy/docker-compose.yml --env-file deploy/.env.example "$@"; }
PY_SHELL=".venv/Scripts/python.exe"
[ -x "services/control-plane/$PY_SHELL" ] || PY_SHELL=".venv/bin/python"

section "1/9 Proto: buf lint"
(cd proto && buf lint)

section "2/9 Go: gofmt / go vet / golangci-lint / go test / go build"
(
  cd services/execution-node
  test -z "$(gofmt -l .)"
  go vet ./...
  if command -v golangci-lint >/dev/null 2>&1; then
    golangci-lint run ./...
  elif [ -x "$HOME/go/bin/golangci-lint.exe" ]; then
    "$HOME/go/bin/golangci-lint.exe" run ./...
  else
    echo "NOTE: golangci-lint not installed; run it in CI"
  fi
  if command -v gcc >/dev/null 2>&1 || command -v clang >/dev/null 2>&1; then
    CGO_ENABLED=1 go test -race ./...
  else
    echo "NOTE: no C compiler on PATH; -race skipped, running go test ./... (run -race in CI)"
    go test ./...
  fi
  go build -o "bin/nemesis-node$(go env GOEXE)" ./cmd/nemesis-node
)

section "3/9 Go: /healthz smoke test"
(
  cd services/execution-node
  NODE_BIN="./bin/nemesis-node$(go env GOEXE)"
  # Use non-default local ports so the smoke node never collides with the
  # full-stack container ports (web 8080 / runner health) on the host.
  "$NODE_BIN" --health-addr 127.0.0.1:18081 --gateway-addr 127.0.0.1:18080 >/tmp/nemesis-node-selfcheck.log 2>&1 &
  NODE_PID=$!
  trap 'kill "$NODE_PID" >/dev/null 2>&1 || true' EXIT
  # Windows loopback connects can fail transiently (WSAEADDRINUSE/WinError 52),
  # so retry until a successful response is captured.
  BODY=""
  for _ in $(seq 1 40); do
    if BODY="$(curl -fsS http://127.0.0.1:18081/healthz 2>/dev/null)"; then
      break
    fi
    sleep 0.25
  done
  if [ -z "$BODY" ]; then
    echo "nemesis-node /healthz did not respond"; exit 1
  fi
  echo "$BODY"
)

section "4/9 Infra: PostgreSQL 16 + pgvector / MinIO (Docker Compose)"
compose up -d
for _ in $(seq 1 60); do
  if compose exec -T postgres pg_isready -U nemesisx -d nemesisx >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
compose exec -T postgres pg_isready -U nemesisx -d nemesisx
for _ in $(seq 1 60); do
  if curl -fsS -m 2 http://127.0.0.1:9000/minio/health/live >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
curl -fsS -m 3 http://127.0.0.1:9000/minio/health/live >/dev/null
echo "PostgreSQL and MinIO are ready"

section "5/9 Database: alembic upgrade head + alembic check"
(
  cd services/control-plane
  "$PY_SHELL" -m alembic upgrade head
  "$PY_SHELL" -m alembic check
)

section "6/9 Control plane: ruff / mypy / pytest (real PostgreSQL, MinIO, Go runner e2e)"
(
  cd services/control-plane
  "$PY_SHELL" -m ruff check .
  "$PY_SHELL" -m mypy app
  "$PY_SHELL" -m pytest -q
)

section "7/9 Web: OpenAPI 3.1 export / typed client / typecheck / unit tests / build"
(
  cd services/control-plane
  "$PY_SHELL" scripts/export_openapi.py
  cd ../../web
  npm run gen:api
  npm run typecheck
  npm test
  npm run build
  # Offline guarantee: Monaco workers are bundled locally and no external CDN
  # URL may appear anywhere in the production bundle.
  find dist/assets -maxdepth 1 -name 'editor.worker-*.js' | grep -q .
  find dist/assets -maxdepth 1 -name 'json.worker-*.js' | grep -q .
  if grep -rlE 'https?://[^" ]*(cdn\.jsdelivr\.net|unpkg\.com|cdnjs\.cloudflare\.com)' dist >/tmp/nemesisx_cdn.txt; then
    echo "External CDN reference found in web build:"; cat /tmp/nemesisx_cdn.txt; exit 1
  fi
  echo "web bundle: Monaco workers bundled locally, no CDN references"
)

section "8/9 Deploy: compose config validation (base + full profile)"
compose config -q
compose --profile full config -q
echo "docker-compose config OK (base + full stack profile)"

section "9/9 Source hygiene: file length + any/ts-ignore scan"
(
  MAX_LINES=600
  : >/tmp/nemesisx_overlines.txt
  # Generated OpenAPI typings (web/src/api/schema.d.ts) are excluded from the
  # line limit; they are regenerated from openapi.json in step 7.
  find services web/src -type f \( -name '*.py' -o -name '*.go' -o -name '*.ts' -o -name '*.tsx' \) \
    -not -path '*/.venv/*' -not -path '*/node_modules/*' -not -path '*/gen/*' -not -path '*/dist/*' \
    -not -path '*/api/schema.d.ts' \
    -print | while IFS= read -r f; do
      n=$(wc -l < "$f")
      if [ "$n" -gt "$MAX_LINES" ]; then echo "$f ($n lines)" >>/tmp/nemesisx_overlines.txt; fi
    done
  if [ -s /tmp/nemesisx_overlines.txt ]; then
    echo "Files over ${MAX_LINES} lines:"; cat /tmp/nemesisx_overlines.txt; exit 1
  fi
  if grep -rnE '(:\s*any(\[|\s|;|,|\)|$)|<any>|\bas\s+any\b|@ts-(ignore|nocheck|expect-error))' \
      web/src --include='*.ts' --include='*.tsx' >/tmp/nemesisx_web_any.txt; then
    echo "Forbidden any/@ts-ignore usage:"; cat /tmp/nemesisx_web_any.txt; exit 1
  fi
  echo "hygiene OK"
)

printf '\nALL SELF-CHECKS PASSED\n'
