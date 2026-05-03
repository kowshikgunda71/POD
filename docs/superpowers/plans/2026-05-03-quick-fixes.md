# Quick Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix two production bugs — false readiness probes on hermes and workflow runner, and broken Alembic migration in the deploy workflow.

**Architecture:** `check_database()` already exists in `src/pod/observability/health.py` and is used correctly by the approval API. The fix wires it into the two services that omitted it. The deploy fix replaces a host-side `alembic upgrade` with `docker compose run --rm app` so it runs inside the Docker network where the `postgres` hostname resolves.

**Tech Stack:** FastAPI, SQLAlchemy asyncpg, GitHub Actions, Docker Compose

**Implementation status (2026-05-03):** Implemented. Hermes and workflow-runner `/ready` now include database checks. Deploy migrations now run through `docker compose run --rm app`. Additional principal-engineer fixes were added: compose app env now interpolates real `.env`/GitHub secret values instead of overriding them with placeholders, the Docker test stack runs Alembic before pytest, and `make test` tears down containers after failures. Local verification: ruff check/format, YAML parse, Alembic history, and full pytest suite pass. Docker execution remains unverified on this machine because `docker` is not installed/on PATH.

---

## File Map

| File | Action | Responsibility |
|------|--------|----------------|
| `src/pod/hermes/api.py` | Modify | Add `check_database` to `/ready` endpoint |
| `src/pod/workflows/runner.py` | Modify | Add `Settings` dependency + `check_database` to `/ready` endpoint |
| `tests/pod/hermes/test_api.py` | Modify | Add new test + update `FakeSettings` + update existing readiness test |
| `tests/pod/workflows/test_runner.py` | Modify | Add new test + add `FakeSettings` + update existing readiness test |
| `.github/workflows/deploy.yml` | Modify | Replace `uv run alembic upgrade head` with `docker compose run --rm` |

---

## Task 1: Fix hermes/api.py readiness probe

**Files:**
- Modify: `src/pod/hermes/api.py:36-44`
- Modify: `tests/pod/hermes/test_api.py`

- [ ] **Step 1: Write the failing test**

Add this test to `tests/pod/hermes/test_api.py`. Also add `from unittest.mock import AsyncMock` to the existing imports and add `database_url` to `FakeSettings`:

```python
# At top of file, add to existing import:
from unittest.mock import AsyncMock

# Update FakeSettings (add database_url):
class FakeSettings:
    internal_api_token = "test-token"
    openai_api_key = "openai-token"
    anthropic_api_key = "anthropic-token"
    database_url = "postgresql+asyncpg://pod:pod@localhost:5432/pod"

# Add new test at the end of the file:
@pytest.mark.asyncio
async def test_hermes_ready_includes_database_check(mocker):
    mocker.patch(
        "pod.hermes.api.check_database",
        new=AsyncMock(return_value={"status": "ok"}),
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ready")

    assert response.status_code == 200
    assert response.json()["checks"]["database"] == {"status": "ok"}
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /Users/kowshikgunda/POD && uv run pytest tests/pod/hermes/test_api.py::test_hermes_ready_includes_database_check -v
```

Expected: `FAILED` — `KeyError: 'database'` or assertion error (key not in response).

- [ ] **Step 3: Implement the fix in hermes/api.py**

Update the import line (line 7) from:
```python
from pod.observability.health import readiness, required_check
```
to:
```python
from pod.observability.health import check_database, readiness, required_check
```

Replace the `ready` function (lines 36–44):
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

- [ ] **Step 4: Run the new test to verify it passes**

```bash
uv run pytest tests/pod/hermes/test_api.py::test_hermes_ready_includes_database_check -v
```

Expected: `PASSED`

- [ ] **Step 5: Update the existing readiness test**

`test_hermes_ready_reports_model_provider_configuration` now fails because it expects the old response shape (no `database` key) and `check_database` tries to hit a real DB.

Replace it with:
```python
@pytest.mark.asyncio
async def test_hermes_ready_reports_model_provider_configuration(mocker):
    mocker.patch(
        "pod.hermes.api.check_database",
        new=AsyncMock(return_value={"status": "ok"}),
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {
            "database": {"status": "ok"},
            "openai_api_key": {"status": "ok"},
            "anthropic_api_key": {"status": "ok"},
            "internal_api_token": {"status": "ok"},
        },
    }
```

- [ ] **Step 6: Run the full hermes test suite**

```bash
uv run pytest tests/pod/hermes/test_api.py -v
```

Expected: All tests pass.

- [ ] **Step 7: Commit**

```bash
git add src/pod/hermes/api.py tests/pod/hermes/test_api.py
git commit -m "fix: add database readiness check to hermes /ready endpoint"
```

---

## Task 2: Fix workflows/runner.py readiness probe

**Files:**
- Modify: `src/pod/workflows/runner.py`
- Modify: `tests/pod/workflows/test_runner.py`

- [ ] **Step 1: Write the failing test**

Update `tests/pod/workflows/test_runner.py`. Add `FakeSettings`, import `get_settings`, and add `AsyncMock`:

```python
# Add to imports at top:
from unittest.mock import AsyncMock
from pod.workflows.runner import app, get_settings, get_workflow_graph

# Add FakeSettings class after existing imports:
class FakeSettings:
    database_url = "postgresql+asyncpg://pod:pod@localhost:5432/pod"

# Add new test at the end of the file:
@pytest.mark.asyncio
async def test_runner_ready_includes_database_check(mocker, fake_graph):
    mocker.patch(
        "pod.workflows.runner.check_database",
        new=AsyncMock(return_value={"status": "ok"}),
    )
    app.dependency_overrides[get_settings] = lambda: FakeSettings()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ready")

    app.dependency_overrides.pop(get_settings, None)

    assert response.status_code == 200
    assert response.json()["checks"]["database"] == {"status": "ok"}
```

- [ ] **Step 2: Run test to verify it fails**

```bash
uv run pytest tests/pod/workflows/test_runner.py::test_runner_ready_includes_database_check -v
```

Expected: `ERROR` — `ImportError: cannot import name 'get_settings' from 'pod.workflows.runner'` (function doesn't exist yet).

- [ ] **Step 3: Implement the fix in runner.py**

Update imports at the top of `src/pod/workflows/runner.py`:

```python
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from pod.config import Settings
from pod.observability.health import check_database, readiness
from pod.observability.logging import install_request_logging
from pod.workflows.graph import build_graph
```

Add `get_settings` function right after the app definition (after `install_request_logging`):

```python
def get_settings() -> Settings:
    return Settings()
```

Replace the `ready` function:

```python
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
                "message": "graph compiled"
                if hasattr(graph, "ainvoke")
                else "graph missing ainvoke",
            },
        }
    )
    return JSONResponse(payload, status_code=status_code)
```

- [ ] **Step 4: Run the new test to verify it passes**

```bash
uv run pytest tests/pod/workflows/test_runner.py::test_runner_ready_includes_database_check -v
```

Expected: `PASSED`

- [ ] **Step 5: Update the existing readiness test**

`test_ready_reports_compiled_graph` now fails because `check_database` tries to hit a real DB. Update it:

```python
@pytest.mark.asyncio
async def test_ready_reports_compiled_graph(mocker, fake_graph):
    mocker.patch(
        "pod.workflows.runner.check_database",
        new=AsyncMock(return_value={"status": "ok"}),
    )
    app.dependency_overrides[get_settings] = lambda: FakeSettings()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ready")

    app.dependency_overrides.pop(get_settings, None)

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["checks"]["workflow_graph"]["status"] == "ok"
    assert response.json()["checks"]["database"] == {"status": "ok"}
```

- [ ] **Step 6: Run the full runner test suite**

```bash
uv run pytest tests/pod/workflows/test_runner.py -v
```

Expected: All tests pass.

- [ ] **Step 7: Commit**

```bash
git add src/pod/workflows/runner.py tests/pod/workflows/test_runner.py
git commit -m "fix: add database readiness check to workflow runner /ready endpoint"
```

---

## Task 3: Fix deploy.yml migration command

**Files:**
- Modify: `.github/workflows/deploy.yml:69-71`

- [ ] **Step 1: Replace the migration step**

In `.github/workflows/deploy.yml`, find the "Run migrations" step (currently lines 69–71):

```yaml
      - name: Run migrations
        run: uv run alembic upgrade head
```

Replace with:

```yaml
      - name: Run migrations
        run: docker compose run --rm app uv run alembic upgrade head
```

`docker compose run --rm app` starts a temporary container using the `app` service definition, inside the Docker Compose network where the `postgres` hostname resolves correctly. `--rm` removes the container after completion.

- [ ] **Step 2: Verify the YAML is still well-formed**

```bash
python3 -c "import yaml; yaml.safe_load(open('.github/workflows/deploy.yml'))" && echo "YAML valid"
```

Expected: `YAML valid`

- [ ] **Step 3: Commit**

```bash
git add .github/workflows/deploy.yml
git commit -m "fix: run alembic migrations inside Docker network in deploy workflow"
```

---

## Task 4: Verify all tests still pass

- [ ] **Step 1: Run the full test suite**

```bash
uv run pytest tests/ -v --tb=short
```

Expected: All tests pass. If any fail, fix them before proceeding.
