# Core Architecture Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix two production-breaking bugs — Hermes crashes on every invocation because `litellm.acompletion()` doesn't understand named model aliases without a Router, and the workflow publishes listings without waiting for human approval because LangGraph has no checkpointer or interrupt.

**Architecture:** LiteLLM Router is initialized once at module level from `config/litellm.yaml` and replaces bare `litellm.acompletion()` calls. The LangGraph workflow uses `AsyncPostgresSaver` for durable checkpointing and `interrupt_before=["publish"]` to pause for human approval. `thread_id` flows through `ListingState` from `start_workflow` → `approval_node` → stored in `approvals` table → looked up on callback → used to resume the graph.

**Tech Stack:** litellm.Router, langgraph-checkpoint-postgres, psycopg[binary], FastAPI, SQLAlchemy, Alembic, httpx, respx

**Implementation status (2026-05-03):** Implemented with two corrections to this draft plan. First, LiteLLM Router is built from `model_list` plus `router_settings`, because `router_settings` is not a direct `Router(...)` keyword. Second, current `psycopg` uses the `binary` extra, not `async`, so the dependency is `psycopg[binary]`. The workflow runner creates an `AsyncPostgresSaver` request dependency and compiles the graph with `interrupt_before=["publish"]`. Only `approve` resumes into publish; `reject` and `block` update checkpoint state without continuing to publish.

---

## File Map

| File | Action | Responsibility |
|------|--------|----------------|
| `pyproject.toml` | Modify | Add `langgraph-checkpoint-postgres`, `psycopg[binary]` |
| `src/pod/hermes/invoke.py` | Modify | Initialize `litellm.Router` from config; use `_router.acompletion()` |
| `src/pod/workflows/state.py` | Modify | Add `thread_id: str` to `ListingState` |
| `src/pod/db.py` | Modify | Add `thread_id` column to `approvals` table definition |
| `migrations/versions/0002_add_thread_id_to_approvals.py` | Create | Alembic migration for `thread_id` column |
| `src/pod/workflows/graph.py` | Modify | `AsyncPostgresSaver` checkpointer + `interrupt_before=["publish"]` |
| `src/pod/workflows/runner.py` | Modify | `thread_id` generation, async graph init, `POST /resume` endpoint |
| `src/pod/workflows/nodes.py` | Modify | `approval_node` sends `thread_id` in `/approvals/send` request |
| `src/pod/approval/api.py` | Modify | `ApprovalSendRequest` gets `thread_id`; stores it; callback looks it up + resumes workflow |
| `tests/pod/hermes/test_invoke.py` | Modify | Update patch targets from `litellm.acompletion` to `_router.acompletion` |
| `tests/pod/workflows/test_runner.py` | Modify | Update `FakeGraph`, add resume endpoint tests |
| `tests/pod/approval/test_api.py` | Modify | Mock resume HTTP call in callback tests |

---

## Task 1: Add new dependencies

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 1: Add dependencies**

```bash
cd /Users/kowshikgunda/POD && uv add langgraph-checkpoint-postgres "psycopg[async]"
```

Expected: `uv.lock` updates, packages install without conflict. `psycopg[async]` (v3) coexists with `psycopg2-binary` — they are different packages with different import paths.

- [ ] **Step 2: Verify imports work**

```bash
uv run python -c "from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver; import psycopg; print('OK')"
```

Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add pyproject.toml uv.lock
git commit -m "chore: add langgraph-checkpoint-postgres and psycopg[async] dependencies"
```

---

## Task 2: Fix LiteLLM Router in invoke.py

**Files:**
- Modify: `src/pod/hermes/invoke.py`
- Modify: `tests/pod/hermes/test_invoke.py`

- [ ] **Step 1: Write a failing test**

Add this test to `tests/pod/hermes/test_invoke.py` (after the existing tests):

```python
@pytest.mark.asyncio
async def test_invoke_uses_router_not_bare_litellm(basic_input):
    from pod.hermes import invoke as hermes_invoke

    content = '{"queue_depth": 0}'
    mock_response = _mock_response(content, model="worker-ops")

    with patch.object(
        hermes_invoke._router,
        "acompletion",
        new=AsyncMock(return_value=mock_response),
    ) as mock_router:
        with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.001):
            result = await invoke(basic_input)

    mock_router.assert_called_once()
    assert isinstance(result, HermesOutput)
```

Add `from unittest.mock import patch` to test_invoke.py imports if not already present (it already has `patch` from existing imports).

- [ ] **Step 2: Run to verify it fails**

```bash
uv run pytest tests/pod/hermes/test_invoke.py::test_invoke_uses_router_not_bare_litellm -v
```

Expected: `FAILED` — `AttributeError: module 'pod.hermes.invoke' has no attribute '_router'`

- [ ] **Step 3: Implement the fix in invoke.py**

Update the imports section (add after existing imports, before the `log = ...` line):

```python
import yaml
from litellm import Router
```

Add the module-level Router initialization after `_SKILLS_DIR` (around line 69):

```python
_CONFIG_PATH = Path(__file__).parent.parent.parent.parent / "config" / "litellm.yaml"
_router = Router(**yaml.safe_load(_CONFIG_PATH.read_text()))
```

In `_completion_with_failover`, replace `litellm.acompletion(` with `_router.acompletion(`:

```python
response = await _router.acompletion(
    model=candidate,
    messages=messages,
    tools=tools,
    tool_choice="auto",
    timeout=COMPLETION_TIMEOUT_S,
)
```

- [ ] **Step 4: Run the new test to verify it passes**

```bash
uv run pytest tests/pod/hermes/test_invoke.py::test_invoke_uses_router_not_bare_litellm -v
```

Expected: `PASSED`

- [ ] **Step 5: Update existing invoke tests**

The existing tests patch `"pod.hermes.invoke.litellm.acompletion"` which is no longer called. Find all occurrences and replace the patch target:

In `tests/pod/hermes/test_invoke.py`, replace every:
```python
patch(
    "pod.hermes.invoke.litellm.acompletion",
    new=AsyncMock(return_value=_mock_response(...)),
)
```
with:
```python
patch.object(
    hermes_invoke._router,
    "acompletion",
    new=AsyncMock(return_value=_mock_response(...)),
)
```

Each patched test also needs `from pod.hermes import invoke as hermes_invoke` at the top or inside the test. Add as module-level import at the top of test_invoke.py:

```python
from pod.hermes import invoke as hermes_invoke
```

- [ ] **Step 6: Run the full invoke test suite**

```bash
uv run pytest tests/pod/hermes/test_invoke.py -v
```

Expected: All tests pass.

- [ ] **Step 7: Commit**

```bash
git add src/pod/hermes/invoke.py tests/pod/hermes/test_invoke.py
git commit -m "fix: initialize litellm.Router from config — resolve named model aliases"
```

---

## Task 3: Add thread_id to state and db schema

**Files:**
- Modify: `src/pod/workflows/state.py`
- Modify: `src/pod/db.py`

- [ ] **Step 1: Add thread_id to ListingState**

In `src/pod/workflows/state.py`, add `thread_id` to the `ListingState` TypedDict (after `approval_id`):

```python
class ListingState(TypedDict, total=False):
    concept_id: str
    store_id: str
    correlation_id: str
    thread_id: str
    current_state: ListingStateValue
    concept_data: dict[str, Any]
    design_spec: dict[str, Any]
    rendered_asset_url: str
    seo_data: dict[str, Any]
    hermes_runs: list[dict[str, Any]]
    policy_decision: dict[str, Any]
    audit_result: dict[str, Any]
    approval_id: str
    listing_id: str
    evidence_bundle_id: str
    error: str | None
```

- [ ] **Step 2: Add thread_id column to approvals table in db.py**

In `src/pod/db.py`, add `thread_id` column to the `approvals` table (after `design_version_id`):

```python
approvals = Table(
    "approvals",
    metadata,
    Column("approval_id", String, primary_key=True),
    Column("concept_id", String, nullable=False, index=True),
    Column("design_version_id", String, nullable=False),
    Column("thread_id", String),
    Column("decision", String),
    Column("decided_by", String),
    Column("requested_at", DateTime(timezone=True), server_default=func.now()),
    Column("decided_at", DateTime(timezone=True)),
)
```

- [ ] **Step 3: Verify no tests break from state change**

```bash
uv run pytest tests/ -v --tb=short -q
```

Expected: All tests pass (the TypedDict change is additive with `total=False`).

- [ ] **Step 4: Commit**

```bash
git add src/pod/workflows/state.py src/pod/db.py
git commit -m "feat: add thread_id field to ListingState and approvals table definition"
```

---

## Task 4: Create Alembic migration for thread_id

**Files:**
- Create: `migrations/versions/0002_add_thread_id_to_approvals.py`

- [ ] **Step 1: Create the migration file**

Create `migrations/versions/0002_add_thread_id_to_approvals.py` with this exact content:

```python
"""add thread_id to approvals

Revision ID: 0002_add_thread_id_to_approvals
Revises: 0001_initial_schema
Create Date: 2026-05-03

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0002_add_thread_id_to_approvals"
down_revision: Union[str, Sequence[str], None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "approvals",
        sa.Column("thread_id", sa.String(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("approvals", "thread_id")
```

- [ ] **Step 2: Verify alembic sees the migration**

```bash
uv run alembic history
```

Expected: Both `0001_initial_schema` and `0002_add_thread_id_to_approvals` appear in history.

- [ ] **Step 3: Commit**

```bash
git add migrations/versions/0002_add_thread_id_to_approvals.py
git commit -m "feat: migration — add thread_id column to approvals table"
```

---

## Task 5: Fix graph.py — add checkpointer and interrupt

**Files:**
- Modify: `src/pod/workflows/graph.py`

The existing `build_graph()` is synchronous and called as `get_workflow_graph()` in runner.py. After this change, `build_graph(database_url)` becomes async. Runner.py is updated in Task 6 — this task only changes graph.py.

- [ ] **Step 1: Write a failing test**

Add to `tests/pod/workflows/test_graph.py`:

```python
@pytest.mark.asyncio
async def test_build_graph_compiles_with_checkpointer(mocker):
    mock_checkpointer = mocker.MagicMock()
    mock_checkpointer.setup = mocker.AsyncMock()

    mocker.patch(
        "pod.workflows.graph.AsyncPostgresSaver.from_conn_string",
        return_value=mock_checkpointer,
    )

    graph = await build_graph("postgresql+asyncpg://pod:pod@localhost:5432/pod")

    assert hasattr(graph, "ainvoke")
    mock_checkpointer.setup.assert_called_once()
```

Also add at the top of `tests/pod/workflows/test_graph.py`:
```python
from pod.workflows.graph import build_graph
```

- [ ] **Step 2: Run to verify it fails**

```bash
uv run pytest tests/pod/workflows/test_graph.py::test_build_graph_compiles_with_checkpointer -v
```

Expected: `FAILED` — `TypeError: build_graph() takes 0 positional arguments` or `build_graph is not async`.

- [ ] **Step 3: Implement the fix in graph.py**

Replace the entire contents of `src/pod/workflows/graph.py` with:

```python
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from pod.workflows.state import ListingState
from pod.workflows.nodes import (
    research_node,
    design_brief_node,
    render_node,
    seo_node,
    policy_node,
    audit_node,
    approval_node,
    publish_node,
    route_after_hermes_node,
    route_after_policy,
    route_after_audit,
    route_after_approval,
)


async def build_graph(database_url: str):
    pg_url = database_url.replace("postgresql+asyncpg://", "postgresql://")
    checkpointer = AsyncPostgresSaver.from_conn_string(pg_url)
    await checkpointer.setup()

    g = StateGraph(ListingState)

    g.add_node("research", research_node)
    g.add_node("design_brief", design_brief_node)
    g.add_node("render", render_node)
    g.add_node("seo", seo_node)
    g.add_node("policy", policy_node)
    g.add_node("audit", audit_node)
    g.add_node("approval", approval_node)
    g.add_node("publish", publish_node)

    g.set_entry_point("research")
    g.add_conditional_edges(
        "research",
        route_after_hermes_node,
        {"continue": "design_brief", "halt": END},
    )
    g.add_conditional_edges(
        "design_brief",
        route_after_hermes_node,
        {"continue": "render", "halt": END},
    )
    g.add_edge("render", "seo")
    g.add_conditional_edges(
        "seo",
        route_after_hermes_node,
        {"continue": "policy", "halt": END},
    )
    g.add_conditional_edges(
        "policy",
        route_after_policy,
        {"audit": "audit", "blocked": END},
    )
    g.add_conditional_edges(
        "audit",
        route_after_audit,
        {"approval": "approval", "blocked": END, "halt": END},
    )
    g.add_conditional_edges(
        "approval",
        route_after_approval,
        {"publish": "publish", "rejected": END, "blocked": END},
    )
    g.add_edge("publish", END)

    return g.compile(
        checkpointer=checkpointer,
        interrupt_before=["publish"],
    )
```

- [ ] **Step 4: Run the new test to verify it passes**

```bash
uv run pytest tests/pod/workflows/test_graph.py::test_build_graph_compiles_with_checkpointer -v
```

Expected: `PASSED`

- [ ] **Step 5: Run the full graph test suite**

```bash
uv run pytest tests/pod/workflows/test_graph.py -v
```

Expected: All tests pass. If existing graph tests call `build_graph()` (sync, no args), update them to `await build_graph("postgresql+asyncpg://...")` with a mocked checkpointer.

- [ ] **Step 6: Commit**

```bash
git add src/pod/workflows/graph.py tests/pod/workflows/test_graph.py
git commit -m "fix: add AsyncPostgresSaver checkpointer and interrupt_before=[publish] to graph"
```

---

## Task 6: Fix runner.py — thread_id, async graph init, resume endpoint

**Files:**
- Modify: `src/pod/workflows/runner.py`
- Modify: `tests/pod/workflows/test_runner.py`

- [ ] **Step 1: Write failing tests**

Update `tests/pod/workflows/test_runner.py`:

**Update `FakeGraph`** to accept `config` kwarg (required after `start_workflow` passes config):

```python
class FakeGraph:
    def __init__(self):
        self.inputs = []
        self.configs = []

    async def ainvoke(self, state, config=None) -> dict:
        self.inputs.append(state)
        self.configs.append(config)
        if isinstance(state, dict):
            return {
                **state,
                "current_state": "approval_requested",
                "approval_id": "approval:concept-1",
            }
        # Command(resume=...) case
        return {"concept_id": "concept-1", "current_state": "published"}
```

**Update the fixture** to also override `get_settings`:

```python
@pytest.fixture
def fake_graph():
    graph = FakeGraph()
    app.dependency_overrides[get_workflow_graph] = lambda: graph
    app.dependency_overrides[get_settings] = lambda: FakeSettings()
    yield graph
    app.dependency_overrides.clear()
```

**Add two new tests** at the end of the file:

```python
@pytest.mark.asyncio
async def test_start_workflow_returns_thread_id(fake_graph):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/workflows/listing/start",
            json={
                "concept_id": "concept-1",
                "store_id": "store-1",
                "correlation_id": "corr-1",
                "concept_data": {"seed": "billable hours joke"},
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert "thread_id" in body
    assert len(body["thread_id"]) == 36  # UUID4 format
    assert body["current_state"] == "approval_requested"


@pytest.mark.asyncio
async def test_resume_workflow_calls_graph_with_decision(fake_graph):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/workflows/listing/resume",
            json={"thread_id": "test-thread-id", "decision": "approve"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["thread_id"] == "test-thread-id"
    assert body["current_state"] == "published"
```

- [ ] **Step 2: Run new tests to verify they fail**

```bash
uv run pytest tests/pod/workflows/test_runner.py::test_start_workflow_returns_thread_id tests/pod/workflows/test_runner.py::test_resume_workflow_calls_graph_with_decision -v
```

Expected: Both `FAILED` — `thread_id` not in response, resume endpoint doesn't exist.

- [ ] **Step 3: Implement the fix in runner.py**

Replace the entire contents of `src/pod/workflows/runner.py` with:

```python
import uuid
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import JSONResponse
from langgraph.types import Command
from pydantic import BaseModel, Field

from pod.config import Settings
from pod.observability.health import check_database, readiness
from pod.observability.logging import install_request_logging
from pod.workflows.graph import build_graph

app = FastAPI(title="POD Workflow Runner")
install_request_logging(app, service_name="workflow-runner")


class WorkflowStartRequest(BaseModel):
    concept_id: str = Field(min_length=1)
    store_id: str = Field(min_length=1)
    correlation_id: str | None = None
    concept_data: dict[str, Any] = {}


class WorkflowResumeRequest(BaseModel):
    thread_id: str = Field(min_length=1)
    decision: str = Field(pattern="^(approve|reject|block)$")


def get_settings() -> Settings:
    return Settings()


async def get_workflow_graph(settings: Settings = Depends(get_settings)):
    return await build_graph(settings.database_url)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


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


@app.post("/workflows/{workflow_name}/start")
async def start_workflow(
    workflow_name: str,
    request: WorkflowStartRequest,
    graph=Depends(get_workflow_graph),
) -> dict[str, Any]:
    if workflow_name != "listing":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="unknown workflow",
        )

    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}}

    initial_state = {
        "concept_id": request.concept_id,
        "store_id": request.store_id,
        "correlation_id": request.correlation_id or request.concept_id,
        "thread_id": thread_id,
        "current_state": "concept_ingested",
        "concept_data": request.concept_data,
    }
    result = await graph.ainvoke(initial_state, config=config)
    return {
        "workflow": workflow_name,
        "concept_id": result["concept_id"],
        "thread_id": thread_id,
        "current_state": result.get("current_state", "approval_requested"),
        "approval_id": result.get("approval_id"),
    }


@app.post("/workflows/{workflow_name}/resume")
async def resume_workflow(
    workflow_name: str,
    request: WorkflowResumeRequest,
    graph=Depends(get_workflow_graph),
) -> dict[str, Any]:
    if workflow_name != "listing":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="unknown workflow",
        )

    config = {"configurable": {"thread_id": request.thread_id}}
    result = await graph.ainvoke(Command(resume=request.decision), config=config)
    return {
        "workflow": workflow_name,
        "thread_id": request.thread_id,
        "current_state": result.get("current_state", "published"),
    }
```

- [ ] **Step 4: Run new tests to verify they pass**

```bash
uv run pytest tests/pod/workflows/test_runner.py::test_start_workflow_returns_thread_id tests/pod/workflows/test_runner.py::test_resume_workflow_calls_graph_with_decision -v
```

Expected: Both `PASSED`

- [ ] **Step 5: Update existing test that checks exact response shape**

`test_start_listing_workflow_invokes_graph` currently asserts exact JSON without `thread_id`. Update it:

```python
@pytest.mark.asyncio
async def test_start_listing_workflow_invokes_graph(fake_graph):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/workflows/listing/start",
            json={
                "concept_id": "concept-1",
                "store_id": "store-1",
                "correlation_id": "corr-1",
                "concept_data": {"seed": "billable hours joke"},
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["workflow"] == "listing"
    assert body["concept_id"] == "concept-1"
    assert body["current_state"] == "approval_requested"
    assert body["approval_id"] == "approval:concept-1"
    assert "thread_id" in body

    # Verify graph was invoked with thread_id in initial state
    assert fake_graph.inputs[0]["concept_id"] == "concept-1"
    assert fake_graph.inputs[0]["thread_id"] == body["thread_id"]
```

- [ ] **Step 6: Run the full runner test suite**

```bash
uv run pytest tests/pod/workflows/test_runner.py -v
```

Expected: All tests pass.

- [ ] **Step 7: Commit**

```bash
git add src/pod/workflows/runner.py tests/pod/workflows/test_runner.py
git commit -m "fix: thread_id generation, async graph init, and resume endpoint in workflow runner"
```

---

## Task 7: Update approval_node to send thread_id

**Files:**
- Modify: `src/pod/workflows/nodes.py:252-292`

- [ ] **Step 1: Update approval_node**

In `src/pod/workflows/nodes.py`, update `approval_node` to include `thread_id` in the `/approvals/send` request. Replace lines 252–292:

```python
async def approval_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="approval", concept_id=state.get("concept_id"))
    approval_id = f"approval:{state['concept_id']}"

    try:
        from pod.config import Settings

        settings = Settings()
        if settings.telegram_chat_id and settings.approval_api_url:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{settings.approval_api_url}/approvals/send",
                    json={
                        "chat_id": settings.telegram_chat_id,
                        "concept_id": state["concept_id"],
                        "thread_id": state.get("thread_id", ""),
                        "design_preview_url": state.get("rendered_asset_url")
                        or "pending",
                        "design_version_id": (state.get("design_spec") or {}).get(
                            "template_id"
                        ),
                    },
                    headers={"X-Token": settings.internal_api_token},
                    timeout=10.0,
                )
                resp.raise_for_status()
                approval_id = resp.json().get("approval_id", approval_id)
    except Exception as exc:
        log.warning(
            "workflow.approval.send_skipped",
            error=str(exc),
            concept_id=state.get("concept_id"),
        )

    new_state: ListingState = {
        **state,
        "approval_id": approval_id,
        "current_state": "approval_requested",
    }
    async with _node_db() as session:
        await _persist_listing(new_state, session)
    return new_state
```

- [ ] **Step 2: Run tests to verify nothing broke**

```bash
uv run pytest tests/ -v --tb=short -q
```

Expected: All tests pass (`thread_id` addition is backwards-compatible — approval API will accept it in Task 8).

- [ ] **Step 3: Commit**

```bash
git add src/pod/workflows/nodes.py
git commit -m "feat: approval_node sends thread_id to approval API for workflow resumption"
```

---

## Task 8: Fix approval/api.py — store thread_id, resume on callback

**Files:**
- Modify: `src/pod/approval/api.py`
- Modify: `tests/pod/approval/test_api.py`

- [ ] **Step 1: Write a failing test**

Add to `tests/pod/approval/test_api.py`. Add `import respx` and `import httpx` to existing imports, and add `approval_api_url` and `internal_api_token` to `FakeSettings`:

```python
import respx
import httpx

# Update FakeSettings to add missing fields:
class FakeSettings:
    internal_api_token = "test-token"
    telegram_bot_token = "telegram-token"
    database_url = "postgresql+asyncpg://pod:pod@localhost:5432/pod"
    approval_api_url = "http://localhost:8000"
```

Add the new test:

```python
@pytest.mark.asyncio
async def test_callback_resumes_workflow_after_decision(mocker):
    session = FakeDbSession()
    session.execute_result = FakeExecuteResult(rowcount=1)

    # Stub the DB lookup for thread_id
    class FakeThreadRow:
        thread_id = "test-thread-123"
    mocker.patch(
        "pod.approval.api._get_thread_id_for_concept",
        new=mocker.AsyncMock(return_value="test-thread-123"),
    )

    app.dependency_overrides[get_settings] = lambda: FakeSettings()
    app.dependency_overrides[get_db_session] = lambda: session

    with respx.mock:
        resume_route = respx.post("http://localhost:8001/workflows/listing/resume").mock(
            return_value=httpx.Response(200, json={"current_state": "published"})
        )

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/approvals/callback",
                headers={"X-Token": "test-token"},
                json={
                    "callback_query_id": "cb-1",
                    "data": "approve:concept-1",
                    "decided_by": "daisy",
                },
            )

    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert resume_route.called
    resume_body = resume_route.calls[0].request.content
    import json
    parsed = json.loads(resume_body)
    assert parsed["thread_id"] == "test-thread-123"
    assert parsed["decision"] == "approve"
```

- [ ] **Step 2: Run to verify it fails**

```bash
uv run pytest tests/pod/approval/test_api.py::test_callback_resumes_workflow_after_decision -v
```

Expected: `FAILED` — `ImportError: cannot import name '_get_thread_id_for_concept'` or the resume call is never made.

- [ ] **Step 3: Implement the fix in approval/api.py**

Add `import httpx` to the existing imports (it's already in the project deps).

Update `ApprovalSendRequest` to add `thread_id`:

```python
class ApprovalSendRequest(BaseModel):
    chat_id: int
    concept_id: str = Field(min_length=1)
    thread_id: str = ""
    design_preview_url: str = Field(min_length=1)
    design_version_id: str | None = None
```

Update `_approval_request_statement` to include `thread_id`:

```python
def _approval_request_statement(
    approval_id: str,
    concept_id: str,
    design_version_id: str,
    thread_id: str = "",
):
    statement = pg_insert(approvals).values(
        approval_id=approval_id,
        concept_id=concept_id,
        design_version_id=design_version_id,
        thread_id=thread_id,
        decision=None,
        decided_by=None,
    )
    return statement.on_conflict_do_update(
        index_elements=[approvals.c.approval_id],
        set_={
            "concept_id": concept_id,
            "design_version_id": design_version_id,
            "thread_id": thread_id,
            "decision": None,
            "decided_by": None,
            "decided_at": None,
        },
    )
```

Add a helper to look up `thread_id` from the DB:

```python
async def _get_thread_id_for_concept(concept_id: str, db_session: Any) -> str:
    if db_session is None:
        return ""
    row = (
        (
            await db_session.execute(
                select(approvals.c.thread_id).where(
                    approvals.c.concept_id == concept_id
                )
            )
        )
        .mappings()
        .first()
    )
    return (row or {}).get("thread_id") or ""
```

Update `send_approval` to persist `thread_id`:

```python
@app.post("/approvals/send", dependencies=[Depends(_require_internal_token)])
async def send_approval(
    request: ApprovalSendRequest,
    telegram: TelegramClient = Depends(get_telegram_client),
    db_session: Any | None = Depends(get_db_session),
) -> dict:
    if db_session is not None:
        try:
            await db_session.execute(
                _approval_request_statement(
                    approval_id=_approval_id(request.concept_id),
                    concept_id=request.concept_id,
                    design_version_id=request.design_version_id or request.concept_id,
                    thread_id=request.thread_id,
                )
            )
            await db_session.commit()
        except Exception as exc:
            await _rollback_if_possible(db_session)
            log.exception(
                "approval.request.persist_failed",
                concept_id=request.concept_id,
                error_type=type(exc).__name__,
            )
            raise

    result = await telegram.send_approval_prompt(
        chat_id=request.chat_id,
        concept_id=request.concept_id,
        design_preview_url=request.design_preview_url,
    )

    message_id = result.get("result", {}).get("message_id")
    return {
        "approval_id": _approval_id(request.concept_id),
        "concept_id": request.concept_id,
        "status": "approval_requested",
        "telegram_message_id": message_id,
    }
```

Update `handle_callback` to look up `thread_id` and resume the workflow:

```python
@app.post("/approvals/callback", dependencies=[Depends(_require_internal_token)])
async def handle_callback(
    request: ApprovalCallbackRequest,
    settings: Settings = Depends(get_settings),
    db_session: Any | None = Depends(get_db_session),
) -> dict[str, str]:
    try:
        decision, concept_id = request.data.split(":", 1)
        current_state = _state_for_decision(decision)
    except (ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="callback data must be one of approve|reject|block|queue:<concept_id>",
        ) from exc

    thread_id = ""
    if db_session is not None:
        try:
            thread_id = await _get_thread_id_for_concept(concept_id, db_session)
            result = await db_session.execute(
                approvals.update()
                .where(approvals.c.approval_id == _approval_id(concept_id))
                .values(
                    decision=decision,
                    decided_by=request.decided_by,
                    decided_at=datetime.now(timezone.utc),
                )
            )
            if getattr(result, "rowcount", None) == 0:
                await _rollback_if_possible(db_session)
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="approval not found",
                )
            await db_session.commit()
        except HTTPException:
            raise
        except Exception as exc:
            await _rollback_if_possible(db_session)
            log.exception(
                "approval.callback.persist_failed",
                concept_id=concept_id,
                decision=decision,
                error_type=type(exc).__name__,
            )
            raise

        if decision in {"approve", "reject", "block"} and thread_id:
            runner_url = settings.approval_api_url.replace(":8000", ":8001")
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    await client.post(
                        f"{runner_url}/workflows/listing/resume",
                        json={"thread_id": thread_id, "decision": decision},
                        headers={"X-Token": settings.internal_api_token},
                    )
            except Exception as exc:
                log.warning(
                    "approval.callback.resume_failed",
                    thread_id=thread_id,
                    decision=decision,
                    error=str(exc),
                )

    return {
        "approval_id": _approval_id(concept_id),
        "concept_id": concept_id,
        "decision": decision,
        "current_state": current_state,
        "decided_by": request.decided_by,
    }
```

- [ ] **Step 4: Run new test to verify it passes**

```bash
uv run pytest tests/pod/approval/test_api.py::test_callback_resumes_workflow_after_decision -v
```

Expected: `PASSED`

- [ ] **Step 5: Update existing callback tests that need respx mocking**

`test_callback_persists_decision` and `test_callback_records_decision_from_button_data` will now try to make HTTP calls to the resume endpoint. The `fake_telegram` fixture uses `db_session = None` — no resume call happens (guarded by `if db_session is not None`). The `fake_db` fixture has a DB session — the resume call WILL be attempted.

Update `test_callback_persists_decision` to mock the resume call:

```python
@pytest.mark.asyncio
async def test_callback_persists_decision(fake_db):
    # Stub thread_id lookup so resume call has a thread_id
    fake_db.execute_result = None  # first execute is thread_id lookup

    with respx.mock:
        respx.post("http://localhost:8001/workflows/listing/resume").mock(
            return_value=httpx.Response(200, json={"current_state": "published"})
        )

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/approvals/callback",
                headers={"X-Token": "test-token"},
                json={
                    "callback_query_id": "cb-1",
                    "data": "reject:concept-1",
                    "decided_by": "daisy",
                },
            )

    assert response.status_code == 200
    assert "UPDATE approvals" in fake_db.sql_for(1)  # index 1 — after thread_id lookup
    assert fake_db.params_for(1)["decision"] == "reject"
    assert fake_db.commits == 1
```

- [ ] **Step 6: Run the full approval test suite**

```bash
uv run pytest tests/pod/approval/test_api.py -v
```

Expected: All tests pass.

- [ ] **Step 7: Commit**

```bash
git add src/pod/approval/api.py tests/pod/approval/test_api.py
git commit -m "fix: store thread_id in approvals and resume workflow on Telegram callback"
```

---

## Task 9: Full regression check

- [ ] **Step 1: Run the complete test suite**

```bash
uv run pytest tests/ -v --tb=short
```

Expected: All tests pass.

- [ ] **Step 2: Run ruff to verify no lint regressions**

```bash
uv run ruff check src/ tests/
```

Expected: `All checks passed!`
