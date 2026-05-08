# Law-Humor POD Autopilot

Automated law-humor print-on-demand pipeline for concept research, design briefs,
approval, listing copy, publishing, and compliance evidence.

## Local Development

```bash
uv sync --dev
uv run pytest -q
```

Create local configuration:

```bash
cp .env.example .env
```

Fill real external API keys in `.env` when you want to call DeepInfra,
Anthropic, Etsy, Printify, Canva, Telegram, AWS, or R2.

## Docker Development

The Docker stack is intended for repeatable local development on any machine
with Docker. It does not require the future local inference hardware.

```bash
cp .env.example .env
docker compose up --build
```

Run migrations against the containerized Postgres:

```bash
docker compose run --rm app uv run alembic upgrade head
```

Run tests inside the app container:

```bash
docker compose run --rm app uv run pytest -q
```

Run the supervised queue worker and Telegram approval bot after filling the
required `.env` values:

```bash
docker compose --profile workers up -d queue-worker telegram-bot
```

Useful service URLs:

- Approval API: `http://localhost:8000`
- Workflow Runner API: `http://localhost:8001`
- Hermes API: `http://localhost:8002`
- Postgres: `postgresql://pod:pod@localhost:5432/pod`
- Redis: `redis://localhost:6379/0`
- ElasticMQ: `http://localhost:9324`

Health endpoints:

- `/health` — liveness only; process is running
- `/ready` — readiness; required dependencies/configuration are usable

## Approval API

Health:

```bash
curl http://localhost:8000/health
```

Send an approval prompt:

```bash
curl -X POST http://localhost:8000/approvals/send \
  -H "Content-Type: application/json" \
  -H "X-Token: $INTERNAL_API_TOKEN" \
  -d '{
    "chat_id": 12345,
    "concept_id": "concept-1",
    "design_preview_url": "https://example.com/preview.png",
    "design_version_id": "design-v1"
  }'
```

Create an owner edit draft for a pending approval:

```bash
curl -X POST http://localhost:8000/operator/approvals/concept-1/edit-draft \
  -H "Content-Type: application/json" \
  -H "X-Token: $INTERNAL_API_TOKEN" \
  -d '{
    "requested_by": "daisy",
    "edit_intent": "Make SEO title clearer and add gift tags",
    "manual_patch": {
      "seo_data": {
        "title": "Billable Hours Lawyer Mug",
        "tags": ["lawyer", "legal humor", "gift"]
      }
    },
    "agent_assist": true
  }'
```

Submit an edit draft back to the approval packet:

```bash
curl -X POST http://localhost:8000/operator/approvals/concept-1/edit-draft/<draft_id>/submit \
  -H "Content-Type: application/json" \
  -H "X-Token: $INTERNAL_API_TOKEN" \
  -d '{"submitted_by": "daisy"}'
```

## Workflow Runner

Start a listing workflow:

```bash
curl -X POST http://localhost:8001/workflows/listing/start \
  -H "Content-Type: application/json" \
  -H "X-Token: $INTERNAL_API_TOKEN" \
  -d '{
    "concept_id": "concept-1",
    "store_id": "store-1",
    "correlation_id": "corr-1",
    "concept_data": {
      "seed": "billable hours joke"
    }
  }'
```

## Hermes Debug API

Invoke a Hermes role directly:

```bash
curl -X POST http://localhost:8002/hermes/invoke \
  -H "Content-Type: application/json" \
  -H "X-Token: $INTERNAL_API_TOKEN" \
  -d '{
    "role": "queue_triage",
    "task_prompt": "Check queue health and summarize stalled jobs.",
    "store_id": "store-1",
    "correlation_id": "debug-queue-1"
  }'
```

## Hermes Agent Sidecar

POD exposes a read-only MCP endpoint on the Hermes API service so NousResearch
Hermes Agent can act as an operator sidecar without direct database, queue, or
marketplace access.

```bash
uv run uvicorn pod.hermes.api:app --host 0.0.0.0 --port 8002
```

Merge `hermes-agent-config/mcp.yaml` into `~/.hermes/config.yaml`, replace the
sample `X-Token` header with your `INTERNAL_API_TOKEN`, then reload Hermes MCP
with `/reload-mcp`. The config uses a tight allowlist for health, queue,
approval, audit, runbook, listing-quality, and model-cutover tools.

Generate fresh session context:

```bash
uv run python -m pod.sidecar.operator_context --store-id store-1
```

Cron-friendly state snapshot for Hermes scheduled checks:

```bash
uv run python -m pod.sidecar.operator_context --store-id store-1 --snapshot-only
```

## Debug Logging

FastAPI services emit JSON request logs with `request_id`, service name, method,
path, status code, and duration. Pass `X-Request-ID` when debugging a specific
call; the same value is echoed in the response and attached to exception logs.

```bash
curl http://localhost:8002/health -H "X-Request-ID: debug-hermes-1"
```

Look for these events:

- `http.request.completed` — request finished with status and duration
- `http.request.failed` — unhandled exception with error type, message, and stack

## Reliability Posture

The local stack uses readiness healthchecks, database pool pre-ping, request IDs,
bounded Hermes completion retry/failover, and safe approval transaction rollback.
For Hermes calls, the primary model is retried before falling back to
`hermes-fallback-1`; exhausted completion attempts return an auditable escalation
payload instead of a silent failure.

## Security Sentinel

POD includes a defensive `security_sentinel` Hermes role and MCP tools for
Hermes Agent/OpenClaw sidecar security checks. The sentinel checks MCP allowlists,
readiness/logging contracts, ignored secret/memory files, and safe recovery plans.

Run a read-only check:

```bash
uv run python scripts/security_self_check.py
```

Create a self-healing plan:

```bash
uv run python scripts/self_heal.py
```

Apply only local, reversible, non-destructive repairs:

```bash
uv run python scripts/self_heal.py --apply-safe
```

Token rotation, queue/database mutations, service restarts, marketplace actions,
and permission changes always require explicit human confirmation.
