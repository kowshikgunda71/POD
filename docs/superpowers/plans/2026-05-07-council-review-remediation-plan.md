# Council Review Remediation Plan — 2026-05-07

## Context

This plan integrates four parallel review lanes:

- Platform architecture and workflow invariants
- Security and external integrations
- Reliability, data, queue, CI/CD
- Product/operator and sidecar flows

The repo currently also has an uncommitted critical-fix pass for evidence timestamps, approval-chain hydration, Etsy OAuth/activation, Printify catalogue config, metadata lookup, and focused tests. Treat that work as the baseline to preserve, then apply the remediation plan below.

## Implementation Status — 2026-05-07

**Current worktree status:** broad remediation pass implemented and verified, not committed yet.

Completed:

1. Security quick pass: insecure/default internal tokens are rejected by readiness and protected endpoints, standalone MCP requires `X-Token`, Docker Compose requires an explicit token, and local service ports bind to `127.0.0.1`.
2. Approval consistency: approval sends include listing/correlation ID, approval decisions write `workflow_resume_outbox`, resume attempts move through `pending` / `in_progress` / `succeeded` / `failed`, and runner reject/block paths persist terminal listing state.
3. Pre-publish invariant: publish now requires a current approved approval, matching workflow thread/listing/design version, policy `pass`, audit `approve_ready`, and a rendered asset before any marketplace mutation.
4. Evidence durability and recovery: live publish persists external marketplace ID/idempotency key, writes canonical bundle payload/hash to DB, uploads/reads back the R2 evidence artifact, and uses `publish_recovery_required` if evidence finalization fails after external mutation.
5. Production vs dry-run split: mock marketplace IDs finish as `mock_published` or `dry_run_published`, never real `published`; production mode fails closed for missing live prerequisites.
6. Live adapter readiness: R2 public URL support and safe fetch guard, Shopify publication IDs and availability verification, Etsy draft default plus active preflight, Printify image upload plus production variant/print-area gate.
7. Sidecar truthfulness: `system_health` probes real readiness endpoints and `queue_stats` uses SQS attributes when configured; unavailable dependencies are reported as unavailable instead of healthy/empty.
8. Ops hardening: approval API DB engine reuse, workflow runner checkpointer/graph reuse, schema constraints/FKs, queue unit tests, and deploy smoke script wiring.

Still open:

1. Confirm-gated mutating MCP tools for approval decisions and owner edit draft create/submit/list/get/cancel remain next.
2. Real credential smokes for Etsy active listing prerequisites, Printify shop-specific variant/placeholder mapping, Shopify publication IDs, and R2 upload/readback still need live `.env`.
3. Docker/deploy smoke was added but still needs a Docker-capable host to run end-to-end.

Verification:

- `uv run ruff check src/ tests/ migrations/versions`
- `uv run pyright src/`
- `uv run pytest` — 144 passed, 4 FastAPI `on_event` deprecation warnings.

## P0 — Stop False Success

### 1. Pre-publish invariant gate

**Problem:** `resume_workflow()` resumes publish by `thread_id` only, and `publish_node()` tolerates missing approval/policy context. A caller with a valid internal token can resume into publish without a durable approved row.

**Files:** `src/pod/workflows/runner.py`, `src/pod/workflows/nodes.py`, `src/pod/approval/api.py`

**Work:**

1. Add a pre-publish guard that loads approval + listing by `thread_id`/workflow attempt.
2. Require decision `approve`, non-empty approving approval record, matching concept/store/listing version, policy not `fail`, audit readiness not blocked, and current checkpoint/listing state publish-eligible.
3. Return/dead-letter with a typed error when the invariant fails.

**Acceptance:** Tests prove publish cannot run with missing approval, wrong thread, stale edit version, rejected/blocked decision, failed policy, or missing audit context.

### 2. Durable resume status and retry path

**Problem:** `_resume_workflow_after_decision()` logs and swallows runner failures after committing approval decisions. Operators can see `approved` while the graph remains interrupted.

**Files:** `src/pod/approval/api.py`, `src/pod/workflows/runner.py`, migrations

**Work:**

1. Add durable resume status: `pending`, `succeeded`, `failed`, `last_error`, `last_attempt_at`, `attempt_count`.
2. Return degraded API state when decision is recorded but resume fails.
3. Add retry endpoint/tool for resume by approval/thread.
4. Persist reject/block listing terminal state in the same consistency path.

**Acceptance:** Runner-down callback test records decision plus resume failure, surfaces it to operator endpoints, and retry resumes or confirms terminal state.

### 3. Publish side-effect ordering and evidence persistence

**Problem:** External marketplace mutation happens before durable evidence persistence. `build_bundle()` computes a bundle but does not write to `evidence_bundles` or R2.

**Files:** `src/pod/workflows/nodes.py`, `src/pod/evidence/bundler.py`, `src/pod/db.py`, migrations

**Work:**

1. Split publish into preflight, external mutation, evidence finalization, and recovery states.
2. Persist marketplace external ID immediately after mutation with idempotency key.
3. Insert canonical evidence payload/hash into `evidence_bundles`.
4. Upload/read back R2 evidence artifact before marking `published`.
5. If evidence finalization fails after external mutation, persist `publish_recovery_required` with external ID, not local correlation ID.

**Acceptance:** DB-down/R2-down tests never mark `published`; recovery state includes marketplace ID and idempotency key.

### 4. Production mode must not mock-publish

**Problem:** Missing marketplace credentials currently produce mock listing IDs and `published`.

**Files:** `src/pod/config.py`, `src/pod/workflows/nodes.py`, readiness endpoints, tests

**Work:**

1. Add explicit `runtime_mode: local|dry_run|production` or `allow_mock_publish`.
2. In production, readiness fails for incomplete selected marketplace credentials.
3. In dry-run, publish state becomes `dry_run_published` or `mock_published`, not `published`.

**Acceptance:** Production config with missing Etsy/Printify/Shopify credentials dead-letters or fails readiness; tests preserve local dry-run behavior separately.

### 5. Security gate hardening

**Problem:** Default internal tokens and standalone MCP create unsafe auth assumptions.

**Files:** `src/pod/config.py`, `src/pod/hermes/api.py`, `src/pod/sidecar/mcp_server.py`, `docker-compose.yml`, `hermes-agent-config/mcp.yaml`

**Work:**

1. Reject known/default tokens (`changeme`, `docker-local-token`) in production readiness/startup.
2. Require high-entropy `INTERNAL_API_TOKEN`.
3. Add `X-Token` dependency to standalone `pod.sidecar.mcp_server`.
4. Bind Docker ports to localhost unless deployment intentionally exposes them behind auth.

**Acceptance:** Anonymous standalone MCP calls fail; production readiness rejects default tokens; local docs show how to generate a token.

## P1 — Make Data and Marketplace Operations Real

### 6. Approval attempts become immutable chain records

**Problem:** Approval history is mutable. `approval:{concept_id}` upserts reset the same row, but evidence expects an ordered chain.

**Work:**

1. Add immutable approval attempt IDs by concept + listing/version/thread.
2. Add `store_id`, `listing_id`, `workflow_thread_id`, `superseded_by`, and `attempt_number`.
3. Keep a single current pending attempt via unique partial constraint.
4. Build evidence from historical attempts, not overwritten fields.

### 7. Schema constraints and idempotency

**Problem:** Tables lack checks/FKs for state, decisions, evidence linkage, and owner-edit relationships.

**Work:**

1. Add check constraints for workflow states and approval decisions.
2. Add FK-like relationships where practical.
3. Add publish idempotency key persisted per approval/listing version.
4. Reuse idempotency keys for retryable Etsy/Printify/Shopify calls.

### 8. Session and engine lifecycle

**Problem:** Engines are created per node/request and disposed after `yield`, with fragile exception cleanup.

**Work:**

1. Move engine/sessionmaker creation to FastAPI lifespan or module-level managed singletons.
2. Add `try/finally` cleanup and rollback on exceptions.
3. Use one DB session in `publish_node` for hydrate, preflight, recovery persistence, and final persistence where feasible.

### 9. Live adapter readiness

**Work:**

1. R2: add `r2_public_base_url`, safe public URL construction, and evidence artifact upload/readback.
2. Asset fetches: block SSRF via domain allowlist/private-IP checks, byte caps, content-type validation, and safe redirect policy.
3. Shopify: require configured publication IDs and verify product is available on at least one channel.
4. Etsy: default to `draft` unless live prerequisites are configured; add image/taxonomy/shipping readiness preflight before activation.
5. Printify: block live mode until variant, print area, and image upload mapping are implemented.

## P2 — Operator Truthfulness and Ergonomics

### 10. Sidecar tools must not lie

**Problem:** Operator tools swallow failures into empty/healthy responses.

**Work:**

1. Return `ok`, `source`, `stub`, `stale`, `error_type`, and `error_summary` on every tool response.
2. Wire `system_health`, `queue_stats`, `audit_tail`, and `cost_summary` to real endpoints or mark explicitly stubbed.
3. Add tests proving API outage is visible to Daisy.

### 11. Confirm-gated sidecar actions

**Work:**

1. Add `approval_decide`, `owner_edit_draft_create`, `owner_edit_draft_submit`, plus list/get/cancel draft tools.
2. Require `actor`, `confirmation_text`, `intent`, and `surface` for mutating tools.
3. Log/audit every state-changing operator action.

### 12. Approval packet becomes canonical owner artifact

**Work:**

1. Include description, price, marketplace/channel, IP risk, low-confidence Hermes runs, owner-edit diff, agent questions, evidence readiness, and blocking/warning sections.
2. Show resume status and recovery-required state.
3. Make Telegram and sidecar both reference the same packet schema.

### 13. Queue/defer semantics

**Problem:** Telegram `Queue` maps to `approval_requested` without durable snooze/reason.

**Work:**

1. Replace `Queue` with `Snooze` or `Needs edits`.
2. Persist reason, actor, reminder time, and state.
3. Add operator filters for deferred approvals.

### 14. Runbooks and docs sync

**Work:**

1. Make runbook catalog load from real runbook files or a machine-readable index.
2. Validate runbook endpoint references against implemented routes.
3. Split docs into “available now” and “planned.”

## P3 — Queue, CI, and Deployment Confidence

### 15. Queue layer hardening

1. Add tests for producer/consumer and malformed messages.
2. Add idempotency ledger.
3. Support async handlers and visibility extension.
4. Add DLQ inspection and queue metrics.

### 16. Readiness and smoke tests

1. Readiness checks schema/migration head, not just `SELECT 1`.
2. Checkpointer setup runs at startup, not per request readiness.
3. Post-deploy smoke starts workflow to interrupt, sends callback/resume, verifies listing/approval consistency, and exercises operator lookup.
4. Add Docker/local smoke script and CI target.

## Recommended Execution Order

1. **Security quick pass:** token rejection, standalone MCP auth, localhost port binding.
2. **Approval state consistency:** resume status/outbox, reject/block listing persistence, terminal policy/audit states.
3. **Pre-publish invariant:** guard publish from stale/missing approval, policy, audit, and owner-edit versions.
4. **Evidence durability:** persist evidence bundle payload/hash and R2 artifact before `published`.
5. **Production/dry-run split:** prevent mock IDs from becoming real published state.
6. **Sidecar truthfulness:** no false-green operator tools, then confirm-gated owner actions.
7. **Live marketplace readiness:** R2 URL/SSRF, Shopify channels, Etsy/Printify preflights.
8. **Operational hardening:** engine lifecycle, schema constraints, queue tests, smoke scripts.

## Verification Matrix

| Area | Required tests |
|------|----------------|
| Approval/resume | runner-down callback, same-decision retry, reject/block DB persistence, wrong thread rejected |
| Publish invariant | no approval, stale edit, failed policy, blocked audit, empty approval chain |
| Evidence | DB insert, R2 write/readback, bundle hash stable, evidence failure recovery |
| Security | default token rejected, anonymous MCP rejected, live ports local-only in compose |
| Marketplace | dry-run vs production, Shopify no publication IDs fails, Etsy activation preflight, Printify missing variants blocked |
| Operator tools | approval API outage visible, no empty false-success, confirm-gated mutation payloads |
| Queue/CI | malformed queue message near-DLQ, idempotent handler, deploy smoke start/resume/operator lookup |
