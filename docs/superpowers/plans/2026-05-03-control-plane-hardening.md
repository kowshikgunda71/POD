# Control-Plane Hardening Plan

**Date:** 2026-05-03
**Status:** Implemented

## Scope

- In: workflow runner auth, approval decision consistency, Telegram queue semantics, mounted MCP auth, docs/tests.
- Out: Docker smoke, marketplace adapters, renderer work, pyright baseline cleanup.

## Findings

1. `POST /workflows/{workflow_name}/start` and `/resume` changed workflow state without requiring `X-Token`.
2. Telegram callbacks resumed checkpointed workflows, but the operator approval endpoint only updated the database and left approved workflows interrupted.
3. `queue:<concept_id>` callbacks wrote `decision="queue"`, removing the approval from the pending queue.
4. Hermes API mounted `/mcp` without token auth; the tool allowlist was read-only, but tools can still reveal operator state.

## Fixes

- Added internal-token guard to workflow runner start/resume endpoints.
- Centralized approval decision handling so Telegram and operator decisions both update pending approvals and resume terminal decisions.
- Made `queue` callbacks non-mutating so approvals remain pending.
- Added pending-only decision updates to prevent stale or repeated callbacks from overwriting completed approvals.
- Protected the Hermes-mounted `/mcp` endpoint with `X-Token`.
- Added `headers.X-Token` to `hermes-agent-config/mcp.yaml`; replace the sample token with `INTERNAL_API_TOKEN` in local Hermes config.

## Verification

- `uv run pytest`: 89 passed.
- `uv run ruff check src/ tests/`: passed.
- `uv run ruff format --check src/ tests/`: passed.
- `uv run python -c "import yaml; yaml.safe_load(open('hermes-agent-config/mcp.yaml')); print('mcp yaml ok')"`: passed.
- `uv run pyright src/`: still reports the known baseline 30 errors.
