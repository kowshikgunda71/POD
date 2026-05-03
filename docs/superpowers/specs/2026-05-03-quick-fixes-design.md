# Quick Fixes Design — Healthchecks + Deploy Migration

**Date**: 2026-05-03
**Status**: Approved
**Scope**: Bug 3 (false readiness probes) + Bug 4 (migration hostname failure in deploy.yml)
**Source**: Gemini audit findings 2.3 and 2.4

---

## 1. Goals

- `/ready` on all three services accurately reflects database reachability — not just API key presence
- Deploy workflow migrations run inside the Docker network where `postgres` hostname resolves

---

## 2. Bug 3 — Incomplete Readiness Probes

### Root Cause

`check_database()` exists in `src/pod/observability/health.py` and is already used correctly in `approval/api.py:117`. The other two services were never wired up.

`src/pod/hermes/api.py:37` — `/ready` checks only API key presence:
```python
readiness({
    "openai_api_key": required_check(settings.openai_api_key),
    "anthropic_api_key": required_check(settings.anthropic_api_key),
    "internal_api_token": required_check(settings.internal_api_token),
})
```

`src/pod/workflows/runner.py:33` — `/ready` checks only graph compilation:
```python
readiness({
    "workflow_graph": {"status": "ok" if hasattr(graph, "ainvoke") else "error", ...}
})
```

### Fix

**`src/pod/hermes/api.py`** — add database check:
```python
@app.get("/ready")
async def ready(settings: Settings = Depends(get_settings)) -> JSONResponse:
    status_code, payload = readiness(
        {
            "database": await check_database(settings.database_url),
            "openai_api_key": required_check(settings.openai_api_key),
            "anthropic_api_key": required_check(settings.anthropic_api_key),
            "internal_api_token": required_check(settings.internal_api_token),
        }
    )
    return JSONResponse(payload, status_code=status_code)
```

Add `check_database` to the import from `pod.observability.health`.
`settings.database_url` is already available — `Settings` has it.

**`src/pod/workflows/runner.py`** — add database check alongside graph check:
```python
from pod.config import Settings
from pod.observability.health import check_database, readiness

def get_settings() -> Settings:
    return Settings()

@app.get("/ready")
async def ready(
    settings: Settings = Depends(get_settings),
    graph=Depends(get_workflow_graph),
) -> JSONResponse:
    status_code, payload = readiness(
        {
            "database": await check_database(settings.database_url),
            "workflow_graph": {
                "status": "ok" if hasattr(graph, "ainvoke") else "error",
                "message": "graph compiled" if hasattr(graph, "ainvoke") else "graph missing ainvoke",
            },
        }
    )
    return JSONResponse(payload, status_code=status_code)
```

### Files Changed
- `src/pod/hermes/api.py` — add `check_database` import + call in `/ready`
- `src/pod/workflows/runner.py` — add `Settings` + `check_database` import + call in `/ready`

---

## 3. Bug 4 — Deploy Migration Hostname

### Root Cause

`deploy.yml:70` runs:
```bash
uv run alembic upgrade head
```

This executes on the GitHub Actions runner host (the M5 Ultra). Alembic's `DATABASE_URL` is `postgresql+asyncpg://pod:pod@postgres:5432/pod`. The `postgres` hostname only resolves inside the Docker network — not on the host. The migration step therefore fails on every deploy.

Docker Compose maps port 5432 to `localhost:5432` on the host, but `asyncpg` is configured with the Docker service hostname `postgres`, not `localhost`.

### Fix

Run migrations inside a temporary container in the Docker network:

```yaml
# deploy.yml — replace:
- name: Run migrations
  run: uv run alembic upgrade head

# with:
- name: Run migrations
  run: docker compose run --rm app uv run alembic upgrade head
```

`docker compose run --rm app` spins up a fresh container using the `app` service definition, inside the Docker Compose network where `postgres` resolves correctly. `--rm` removes the container after the migration completes.

### File Changed
- `.github/workflows/deploy.yml` — one line in the "Run migrations" step

---

## 4. Testing

**Healthcheck tests:**
- Unit: mock `check_database` to return `{"status": "ok"}` and `{"status": "error"}` — assert HTTP 200 and 503 respectively for each service
- Integration: bring up `docker-compose.test.yml`, verify all three `/ready` endpoints return 200 when DB is up

**Migration fix:**
- Verified by running the deploy workflow and confirming the migration step completes green
- No unit test needed — this is a CI configuration change
