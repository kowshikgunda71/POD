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

Useful service URLs:

- Approval API: `http://localhost:8000`
- Workflow Runner API: `http://localhost:8001`
- Hermes API: `http://localhost:8002`
- Postgres: `postgresql://pod:pod@localhost:5432/pod`
- Redis: `redis://localhost:6379/0`
- ElasticMQ: `http://localhost:9324`

## Approval API

Health:

```bash
curl http://localhost:8000/health
```

Send an approval prompt:

```bash
curl -X POST http://localhost:8000/approvals/send \
  -H "Content-Type: application/json" \
  -H "X-Token: change_me_in_production" \
  -d '{
    "chat_id": 12345,
    "concept_id": "concept-1",
    "design_preview_url": "https://example.com/preview.png",
    "design_version_id": "design-v1"
  }'
```

## Workflow Runner

Start a listing workflow:

```bash
curl -X POST http://localhost:8001/workflows/listing/start \
  -H "Content-Type: application/json" \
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
  -H "X-Token: docker-local-token" \
  -d '{
    "role": "queue_triage",
    "task_prompt": "Check queue health and summarize stalled jobs.",
    "store_id": "store-1",
    "correlation_id": "debug-queue-1"
  }'
```
