# Operator Sidecar Design: Hermes Agent / OpenClaw

Date: 2026-04-30

## Goal

Add Hermes Agent or OpenClaw as an optional operator sidecar for the Law-Humor POD Autopilot without removing or replacing existing components.

The first sidecar roles are:
- Ops copilot for incidents, runbooks, queues, cost summaries, and health checks.
- Approval concierge for richer pending-approval review, explanation, regeneration requests, and explicit approval decisions.

## Non-Goals

- Do not replace `src/pod/hermes/invoke.py`.
- Do not replace LangGraph workflow execution.
- Do not let the sidecar publish listings.
- Do not let the sidecar write directly to Postgres, Redis, SQS, Etsy, Printify, Canva, or R2.
- Do not allow autonomous approval, rejection, blocking, queue purge, or marketplace mutation.

## Architecture

The existing production path remains:

```text
n8n -> LangGraph -> POD Hermes invoke() -> workers/adapters -> evidence
```

The sidecar adds a human-facing control plane:

```text
Telegram/CLI -> Hermes Agent or OpenClaw -> Operator API / Approval API -> POD-owned state changes
```

The sidecar reads system context from POD-owned endpoints and proposes actions. State-changing actions require explicit Daisy confirmation and are executed only through audited POD APIs.

## Components

### Operator Sidecar

Can be Hermes Agent or OpenClaw.

Responsibilities:
- Maintain conversational continuity with Daisy.
- Summarize health, queue, approval, cost, and runbook context.
- Explain pending approvals and incidents.
- Ask for explicit confirmation before mutations.
- Call only approved POD endpoints.

### Operator API Surface

New POD-owned internal API surface.

Read-only endpoints:
- `GET /operator/health/summary`
- `GET /operator/queues`
- `GET /operator/workflows/recent-failures`
- `GET /operator/costs/summary`
- `GET /operator/runbooks/{id}`
- `GET /operator/approvals`
- `GET /operator/approvals/{id}`
- `GET /operator/listings/{concept_id}/context`
- `GET /operator/designs/{design_version_id}/summary`

Confirm-gated endpoints:
- `POST /operator/queues/{name}/pause`
- `POST /operator/queues/{name}/resume`
- `POST /operator/dlq/retry`
- `POST /operator/incidents`
- `POST /operator/approvals/{id}/decision`
- `POST /operator/approvals/{id}/regenerate`

### Existing POD Hermes Layer

Remains the bounded LLM module:

```text
invoke(HermesInput) -> HermesOutput
```

No current POD Hermes roles are removed. The sidecar may ask for analysis through existing APIs when useful, but it does not become the workflow runtime.

## Ops Copilot Flow

1. Daisy asks a question in Telegram or CLI.
2. The sidecar fetches system context through read-only Operator API endpoints.
3. The sidecar summarizes likely cause, impact, and next steps.
4. If action is needed, the sidecar asks Daisy for explicit confirmation.
5. The sidecar calls a confirm-gated Operator API endpoint.
6. POD records the action, actor, surface, correlation ID, confirmation text, and result.

## Approval Concierge Flow

1. LangGraph reaches `approval_requested`.
2. Daisy asks the sidecar to show or explain pending approvals.
3. The sidecar fetches approval context, preview URL, policy notes, design metadata, concept summary, and prior attempts.
4. Daisy asks questions or chooses an action.
5. Decisions and regeneration requests go through Approval API or Operator API extensions.
6. LangGraph continues from the resulting state.

## Audit Requirements

Every sidecar mutation records:
- `actor`
- `surface`
- `intent`
- `confirmation_text`
- `correlation_id`
- `action_result`
- `timestamp`

## Rollout

1. Document sidecar architecture and flows in Obsidian.
2. Add read-only Operator API endpoints.
3. Add approval context endpoint and approval decision/regeneration actions.
4. Add queue pause/resume/retry actions.
5. Connect Hermes Agent or OpenClaw to the Operator API.
6. Add smoke tests for read endpoints, confirmation enforcement, and audit writes.

## Acceptance Criteria

- Daisy can ask for approval context through the sidecar.
- Daisy can ask for incident/runbook context through the sidecar.
- Sidecar mutations require explicit confirmation.
- Sidecar mutations are audited.
- Existing LangGraph listing workflow still runs without depending on Hermes Agent or OpenClaw.
- Existing POD Hermes `invoke()` contract remains unchanged.
