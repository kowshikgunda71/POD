# Core Architecture Fixes — LiteLLM Router + LangGraph Approval Loop

**Date**: 2026-05-03
**Status**: Approved
**Scope**: Bug 1 (broken LiteLLM seam) + Bug 2 (approval bypass in LangGraph)
**Source**: Gemini audit findings 2.1 and 2.2

---

## 1. Goals

- Hermes agents resolve named model aliases (`orchestrator-primary`, `worker-seo`, etc.) from `config/litellm.yaml` via `litellm.Router` — no more runtime crash on every invocation
- The workflow pauses durably at `publish` and waits for a human Telegram decision before proceeding — approval bypass eliminated
- Workflow state survives process restarts via Postgres checkpointing

---

## 2. Bug 1 — LiteLLM Router

### Root Cause

`src/pod/hermes/invoke.py:127` calls:
```python
response = await litellm.acompletion(model="orchestrator-primary", ...)
```

`litellm.acompletion()` with a named alias requires a `litellm.Router` initialized from the config. Without it, litellm attempts to call a provider literally named `"orchestrator-primary"`, which doesn't exist — crash on every Hermes invocation.

`config/litellm.yaml` has a complete `model_list` and `router_settings.fallbacks` that are never loaded.

### Fix

Initialize a module-level `Router` from the config file. Replace bare `litellm.acompletion()` calls with `_router.acompletion()`.

**`src/pod/hermes/invoke.py`** — add at module level (after existing imports):

```python
import yaml
from litellm import Router

_CONFIG_PATH = Path(__file__).parent.parent.parent.parent / "config" / "litellm.yaml"
_router = Router(**yaml.safe_load(_CONFIG_PATH.read_text()))
```

Replace `litellm.acompletion(...)` in `_completion_with_failover` with `_router.acompletion(...)`:

```python
response = await _router.acompletion(
    model=candidate,
    messages=messages,
    tools=tools,
    tool_choice="auto",
    timeout=COMPLETION_TIMEOUT_S,
)
```

The existing 3-attempt failover loop (`_completion_with_failover`) is retained — it provides explicit attempt logging and recovery telemetry that the Router's internal fallbacks don't surface. The Router's fallbacks and the custom loop are complementary: Router handles provider-level failures, the loop handles retry cadence and audit trail.

Remove the now-redundant top-level `import litellm` and replace with `from litellm import Router` (keep `litellm.completion_cost` call — use `import litellm` only for that).

### Files Changed
- `src/pod/hermes/invoke.py` — add Router init, update `_completion_with_failover`, adjust imports

---

## 3. Bug 2 — LangGraph Approval Loop

### Root Cause

`src/pod/workflows/graph.py:85`:
```python
return g.compile()
```

No `checkpointer` — state is in-memory only, lost on process restart.
No `interrupt_before` — graph runs straight through `approval → publish` without pausing.

`src/pod/workflows/runner.py:65`:
```python
result = await graph.ainvoke(initial_state)
```

Blocks the entire HTTP request until the workflow completes. With the graph running research → publish in one shot, this times out and publishes without any human gate.

### Architecture

```
POST /workflows/listing/start
    │
    ▼
graph.ainvoke(initial_state, config={thread_id})
    │
    ├─ research → design_brief → render → seo → policy → audit
    │
    └─ INTERRUPT at "publish" ← interrupt_before=["publish"]
         │
         ▼
    State checkpointed in Postgres
    Returns: {thread_id, status: "approval_requested"}

Telegram callback arrives → POST /approvals/callback
    │
    ▼
approval/api.py updates DB decision
    │
    ▼
POST http://workflow-runner:8001/workflows/listing/resume
    Body: {thread_id, decision}

POST /workflows/listing/resume
    │
    ▼
graph.ainvoke(Command(resume=decision), config={thread_id})
    │
    └─ publish → END
```

### New Dependencies

```toml
# pyproject.toml — add to dependencies
"langgraph-checkpoint-postgres>=2.0.0",
"psycopg[async]>=3.2.0",
```

`psycopg[async]` (v3) is required by `langgraph-checkpoint-postgres`. It coexists with the existing `psycopg2-binary` — they are different packages with different import names.

### Fix: graph.py

`build_graph()` becomes `async` to allow `AsyncPostgresSaver.from_conn_string()` setup:

```python
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command

async def build_graph(database_url: str):
    # Convert asyncpg URL to psycopg3 URL (different driver prefix)
    pg_url = database_url.replace("postgresql+asyncpg://", "postgresql://")
    checkpointer = AsyncPostgresSaver.from_conn_string(pg_url)
    await checkpointer.setup()  # creates checkpoint tables if not present

    g = StateGraph(ListingState)
    # ... all existing nodes and edges unchanged ...

    return g.compile(
        checkpointer=checkpointer,
        interrupt_before=["publish"],
    )
```

### Fix: runner.py

Add `thread_id` generation, fire-and-forget invocation (returns immediately at interrupt), and a new `/resume` endpoint:

```python
import uuid
from langgraph.types import Command
from pod.config import Settings

def get_settings() -> Settings:
    return Settings()

# Replace synchronous graph dependency with async factory
async def get_workflow_graph(settings: Settings = Depends(get_settings)):
    return await build_graph(settings.database_url)

@app.post("/workflows/{workflow_name}/start")
async def start_workflow(
    workflow_name: str,
    request: WorkflowStartRequest,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    if workflow_name != "listing":
        raise HTTPException(status_code=404, detail="unknown workflow")

    thread_id = str(uuid.uuid4())
    graph = await build_graph(settings.database_url)
    config = {"configurable": {"thread_id": thread_id}}

    initial_state = {
        "concept_id": request.concept_id,
        "store_id": request.store_id,
        "correlation_id": request.correlation_id or request.concept_id,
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


class WorkflowResumeRequest(BaseModel):
    thread_id: str = Field(min_length=1)
    decision: str = Field(pattern="^(approve|reject|block)$")


@app.post("/workflows/{workflow_name}/resume")
async def resume_workflow(
    workflow_name: str,
    request: WorkflowResumeRequest,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    if workflow_name != "listing":
        raise HTTPException(status_code=404, detail="unknown workflow")

    graph = await build_graph(settings.database_url)
    config = {"configurable": {"thread_id": request.thread_id}}
    result = await graph.ainvoke(Command(resume=request.decision), config=config)
    return {
        "workflow": workflow_name,
        "thread_id": request.thread_id,
        "current_state": result.get("current_state", "published"),
    }
```

### Fix: approval/api.py

`handle_callback` already updates the DB. Add a call to the workflow runner resume endpoint after a successful DB update:

```python
from pod.config import Settings
import httpx

@app.post("/approvals/callback", dependencies=[Depends(_require_internal_token)])
async def handle_callback(
    request: ApprovalCallbackRequest,
    settings: Settings = Depends(get_settings),
    db_session: Any | None = Depends(get_db_session),
) -> dict[str, str]:
    # ... existing DB update logic unchanged ...

    # Resume the workflow if decision is terminal (approve/reject/block)
    if decision in {"approve", "reject", "block"}:
        thread_id = concept_id  # thread_id == concept_id (set in start_workflow)
        async with httpx.AsyncClient() as client:
            await client.post(
                f"{settings.approval_api_url.replace(':8000', ':8001')}/workflows/listing/resume",
                json={"thread_id": thread_id, "decision": decision},
                headers={"X-Token": settings.internal_api_token},
                timeout=10.0,
            )

    return {
        "approval_id": _approval_id(concept_id),
        "concept_id": concept_id,
        "decision": decision,
        "current_state": current_state,
        "decided_by": request.decided_by,
    }
```

> **Note on thread_id**: `start_workflow` generates a `uuid4()` as `thread_id` and returns it to the caller. The `approval_node` (in `workflows/nodes.py`) calls `/approvals/send` and includes `thread_id` in the request body. The approval API stores it in the `approvals` table. When the callback arrives with `concept_id`, the API looks up `thread_id` from the approvals row and passes it to the resume endpoint. This requires `thread_id` to be added to the `ApprovalSendRequest` Pydantic model and the `approvals` table (via the migration below).

### Alembic Migration

One new migration to add `thread_id` column to the `approvals` table:

```python
# migrations/versions/XXXX_add_thread_id_to_approvals.py
def upgrade() -> None:
    op.add_column(
        "approvals",
        sa.Column("thread_id", sa.String(), nullable=True),
    )

def downgrade() -> None:
    op.drop_column("approvals", "thread_id")
```

LangGraph's `AsyncPostgresSaver.setup()` creates its own checkpoint tables automatically — no manual migration needed for those.

### Files Changed
- `pyproject.toml` — add `langgraph-checkpoint-postgres`, `psycopg[async]`
- `src/pod/hermes/invoke.py` — Router init + `_router.acompletion()` replacement
- `src/pod/workflows/graph.py` — `AsyncPostgresSaver` checkpointer + `interrupt_before`
- `src/pod/workflows/runner.py` — `thread_id` generation, resume endpoint, async graph init
- `src/pod/approval/api.py` — call workflow runner resume on callback
- `migrations/versions/XXXX_add_thread_id_to_approvals.py` — new migration

---

## 4. Testing Strategy

**LiteLLM Router:**
- Unit: mock `_router.acompletion` — verify `invoke()` uses router, not bare litellm
- Integration: call `invoke()` with a real role and mock API key — verify no `model not found` error

**LangGraph Approval Loop:**
- Unit: mock `build_graph` — verify `start_workflow` returns `thread_id`
- Unit: mock graph `.ainvoke(Command(...))` — verify `resume_workflow` passes decision correctly
- Integration: full workflow run with a mock approval callback — verify listing stays at `approval_requested` until resume, then transitions to `published` after approve
