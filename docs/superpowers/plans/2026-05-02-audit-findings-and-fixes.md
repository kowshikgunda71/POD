# LawHumorPOD Audit Findings & Implementation Plan

**Date:** 2026-05-02
**Role:** Principal Engineer / Architect / SRE
**Status:** Fixes Implemented 2026-05-03

## 1. Executive Summary
A comprehensive audit of the LawHumorPOD v3.7 codebase across architectural, implementation, and SRE domains revealed critical defects that compromise the core mission of an "Autopilot" POD pipeline. The most significant issues are the total bypass of the human approval gate in the workflow engine and the broken LiteLLM "seam" that prevents cloud-to-local migration.

## 2. Critical Findings

### 2.1 Architectural: Broken LiteLLM Seam
The system fails to load `config/litellm.yaml`. Instead of using `litellm.Router`, the implementation in `src/pod/hermes/invoke.py` calls `litellm.acompletion()` directly with alias names like `orchestrator-primary`.
*   **Impact:** The system will crash at runtime when calling these aliases.
*   **Root Cause:** Missing `Router` initialization and redundant/conflicting custom failover logic in `invoke.py`.

### 2.2 Functional: Synchronous Workflow & Approval Bypass
The LangGraph in `src/pod/workflows/graph.py` is compiled without checkpointers or interrupts.
*   **Impact:**
    1.  **Approval Bypass:** The workflow sends an approval prompt but immediately proceeds to the `publish` node, publishing listings without waiting for a human decision.
    2.  **Brittle Execution:** The entire multi-agent, multi-minute pipeline runs in a single HTTP request, causing inevitable timeouts and total state loss on failure.

### 2.3 SRE: Incomplete Readiness Probes
The `/ready` healthcheck endpoints in `hermes/api.py` and `workflows/runner.py` only check for API key presence.
*   **Impact:** The system will falsely report "Ready" even if the Postgres database is down or unreachable.
*   **Root Cause:** Omission of the `check_database` call in the FastAPI readiness dependency.

### 2.4 CI/CD: Faulty Deployment Migration
The `.github/workflows/deploy.yml` runs database migrations on the GitHub runner host rather than inside the Docker network.
*   **Impact:** The migration step fails to resolve the `postgres` container hostname, causing all deployments to stall.

## 3. Recommended Implementation Plan

### Phase 1: Infrastructure & Observability (High Priority)
1.  **Fix CI/CD:** Update `deploy.yml` to run migrations via `docker compose run`.
2.  **Enforce Healthchecks:** Include `await check_database(settings.database_url)` in all `/ready` endpoints.

### Phase 2: LiteLLM Router Integration (Architectural Seam)
1.  **Initialize Router:** Update `src/pod/hermes/invoke.py` to initialize a global `litellm.Router` from `config/litellm.yaml`.
2.  **Refactor Invoke:** Use `router.acompletion()` and remove custom fallback/retry loops to allow the config file to govern model behavior.

### Phase 3: Workflow Reliability & Approval Integrity
1.  **Add Checkpointing:** Use `AsyncPostgresSaver` in `graph.py` to persist workflow state.
2.  **Implement Interrupts:** Add `interrupt_before=["publish"]` to the graph compilation.
3.  **Approval Resumption:** Update `src/pod/approval/api.py` to resume the workflow thread using the `thread_id` upon receiving the Telegram callback.

## 4. Verification Strategy
- **Static Analysis:** Run `make typecheck` to ensure Router integration is sound.
- **Integration Testing:** Trigger a manual listing workflow and verify the `listings` table state halts at `approval_requested` without proceeding to `published`.
- **CI Verification:** Ensure `deploy.yml` completes successfully on the self-hosted runner.

## 5. Implementation Results — 2026-05-03

Implemented the audit fixes:
- LiteLLM Router now loads `config/litellm.yaml`; Hermes uses `_router.acompletion()` for named aliases.
- Workflow runner compiles the graph with a Postgres checkpointer and static interrupt before `publish`.
- `thread_id` now flows through workflow state, approval requests, the approvals table, Telegram callback handling, and workflow resume.
- Reject/block callbacks update checkpoint state without resuming into publish.
- Hermes/workflow readiness now checks database reachability.
- Deploy migrations now run inside the Docker network.
- Compose env values now interpolate real `.env`/secret values instead of overriding them with placeholders.

Verification:
- `uv run pytest`: 85 passed.
- `uv run ruff check src/ tests/ migrations/versions/0002_add_thread_id_to_approvals.py`: passed.
- `uv run ruff format --check src/ tests/ migrations/versions/0002_add_thread_id_to_approvals.py`: passed.
- `uv run alembic history`: shows `0002_add_thread_id_to_approvals`.
- `uv run pyright src/`: still reports the known baseline 30 errors.
- Docker compose execution remains pending because Docker is unavailable on this machine.
