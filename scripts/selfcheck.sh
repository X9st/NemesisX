#!/usr/bin/env bash
# NemesisX Milestone 0 self-check (run from the repository root).
# Usage: bash scripts/selfcheck.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

section() { printf '\n===== %s =====\n' "$1"; }

section "1/7 Proto: buf lint"
(cd proto && buf lint)

section "2/7 Go: gofmt / go vet / go test / go build"
(
  cd services/execution-node
  test -z "$(gofmt -l .)"
  go vet ./...
  if command -v gcc >/dev/null 2>&1 || command -v clang >/dev/null 2>&1; then
    CGO_ENABLED=1 go test -race ./...
  else
    echo "NOTE: no C compiler on PATH; -race skipped, running go test ./... (run -race in CI)"
    go test ./...
  fi
  go build -o bin/nemesis-node ./cmd/nemesis-node
)

section "3/7 Go: /healthz smoke test"
(
  cd services/execution-node
  ./bin/nemesis-node --health-addr 127.0.0.1:8081 >/tmp/nemesis-node-selfcheck.log 2>&1 &
  NODE_PID=$!
  trap 'kill "$NODE_PID" >/dev/null 2>&1 || true' EXIT
  for _ in $(seq 1 30); do
    curl -fsS http://127.0.0.1:8081/healthz >/dev/null 2>&1 && break
    sleep 0.2
  done
  curl -fsS http://127.0.0.1:8081/healthz
  echo
)

section "4/7 Control plane: ruff / mypy / pytest"
(
  cd services/control-plane
  PY=".venv/Scripts/python.exe"
  [ -x "$PY" ] || PY=".venv/bin/python"
  "$PY" -m ruff check .
  "$PY" -m mypy app
  "$PY" -m pytest -q
)

section "5/7 Web: typecheck / build"
(
  cd web
  npm run typecheck
  npm run build
)

section "6/7 Deploy: compose config validation"
docker compose -f deploy/docker-compose.yml --env-file deploy/.env.example config -q
echo "docker-compose config OK"

section "7/7 Source hygiene: file length + any/ts-ignore scan"
(
  MAX_LINES=600
  : >/tmp/nemesisx_overlines.txt
  find services web/src -type f \( -name '*.py' -o -name '*.go' -o -name '*.ts' -o -name '*.tsx' \) \
    -not -path '*/.venv/*' -not -path '*/node_modules/*' -not -path '*/gen/*' -not -path '*/dist/*' \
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
