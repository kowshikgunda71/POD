#!/usr/bin/env bash
set -euo pipefail

if [ -z "${INTERNAL_API_TOKEN:-}" ]; then
  echo "INTERNAL_API_TOKEN is required for deploy smoke"
  exit 1
fi

for port in 8000 8001 8002; do
  curl -fsS "http://localhost:${port}/ready" >/dev/null
done

unauthorized_code="$(
  curl -sS -o /dev/null -w "%{http_code}" \
    -X POST \
    -H "Content-Type: application/json" \
    -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' \
    "http://localhost:8002/mcp"
)"
if [ "${unauthorized_code}" != "401" ]; then
  echo "Expected unauthorized MCP request to return 401, got ${unauthorized_code}"
  exit 1
fi

curl -fsS \
  -X POST \
  -H "Content-Type: application/json" \
  -H "X-Token: ${INTERNAL_API_TOKEN}" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  "http://localhost:8002/mcp" |
  python -c '
import json
import sys

payload = json.load(sys.stdin)
tools = payload.get("result", {}).get("tools", [])
names = {tool.get("name") for tool in tools}
required = {"system_health", "queue_stats", "security_self_check"}
missing = required - names
if missing:
    raise SystemExit(f"missing MCP tools: {sorted(missing)}")
'

approval_code="$(
  curl -sS -o /dev/null -w "%{http_code}" \
    "http://localhost:8000/operator/approvals?store_id=smoke"
)"
if [ "${approval_code}" != "401" ]; then
  echo "Expected approval operator endpoint to return 401, got ${approval_code}"
  exit 1
fi

workflow_code="$(
  curl -sS -o /dev/null -w "%{http_code}" \
    -X POST \
    -H "Content-Type: application/json" \
    -d '{"concept_id":"smoke","store_id":"smoke"}' \
    "http://localhost:8001/workflows/listing/start"
)"
if [ "${workflow_code}" != "401" ]; then
  echo "Expected workflow start endpoint to return 401, got ${workflow_code}"
  exit 1
fi

docker compose exec -T postgres psql -U pod -d pod -tAc \
  "SELECT version_num FROM alembic_version" |
  grep -q "0007_expand_listing_state_constraint"

for service in queue-worker telegram-bot; do
  if ! docker compose ps --status running --services | grep -qx "${service}"; then
    echo "Expected ${service} to be running"
    docker compose ps "${service}"
    exit 1
  fi
done

python - <<'PY'
import socket

for host, port in [
    ("localhost", 5432),
    ("localhost", 6379),
    ("localhost", 9324),
]:
    with socket.create_connection((host, port), timeout=3):
        pass
PY

echo "Deploy smoke passed"
