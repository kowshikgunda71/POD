# PM Launch Readiness Plan — 2026-05-07

## Context

This plan starts from the current repo state after the council remediation work and the no-hardware launch cleanup. Local verification is strong (`169 passed`, `pyright` clean, `ruff check` clean, `ruff format --check` clean), but the system is not launch-ready until the remaining operational/product gaps are closed.

Working tree status at review time:

- `main` branch is clean except untracked `.claude/agent-memory/`.
- Latest commits include workflow resume outbox/schema constraints, engine singleton refactor, confirm-gated owner-edit sidecar tools, and architect-council agent memory.

## Already Done

### Core Workflow Safety

- Workflow runner uses Postgres checkpointing and interrupts before publish.
- Approval decisions persist durable resume outbox status.
- Reject/block paths persist terminal listing state.
- Publish requires approved attempt + matching thread/listing/design version + policy/audit/rendered-asset gates.
- Real `published` requires marketplace mutation plus evidence DB/R2 finalization.
- Mock/dry-run publishes use `mock_published` or `dry_run_published`.
- Evidence recovery state preserves marketplace external ID and idempotency key.

### Security / Ops

- Default/placeholder internal tokens are rejected.
- Standalone and Hermes-mounted MCP require `X-Token`.
- Docker Compose service ports bind to `127.0.0.1`.
- Approval API DB engine and workflow runner checkpointer/graph are reused across requests.
- Schema constraints and queue unit tests exist.
- Deploy smoke checks readiness, MCP auth, protected routes, Alembic head, and local infra sockets.

### Operator / Product Surface

- Approval API supports send/callback, approve/reject/block, approval list/lookup.
- Owner edit drafts exist, with manual patch + optional Hermes assist + stale-draft rejection.
- Sidecar MCP has approval lookup/listing tools plus confirm-gated owner edit draft create/submit.
- Review packets exist, but are still compact and not yet enough for a non-technical owner to confidently approve.

## P0 Launch Blockers

### 1. State Constraint Mismatch — Done 2026-05-07

Workflow emitted states that DB constraints did not allow:

- `render_started`
- `mock_published`
- `dry_run_published`
- `publish_recovery_required`

**Why it matters:** live persistence can fail exactly when the system enters useful operational/recovery states.

**Acceptance:**

- `LISTING_STATES`, migration constraints, and `ListingStateValue` stay in sync.
- Add a test that fails if Python workflow states and DB allowed states drift.

**Implemented:** runtime state allowlist and `ListingStateValue` now match; migration `0007_expand_listing_state_constraint` updates `ck_listings_state_valid`; drift tests compare runtime, workflow literals, latest migration, and downgrade states.

### 2. Critical Persistence Must Not Be Swallowed — Done 2026-05-07

`_persist_listing()` still defaults to soft persistence for low-risk pre-mutation workflow writes, but publish-critical paths now fail loudly or preserve recovery context.

**Acceptance:**

- Pre-mutation persistence can still degrade safely where appropriate.
- Post-marketplace external ID and recovery state persistence failures are surfaced as hard errors or a durable recovery path.
- Tests prove marketplace mutation cannot be reported as safely handled if external ID/recovery state was not persisted.

**Implemented:** strict persistence after real marketplace mutation, strict real recovery-state persistence, strict final real published-state persistence, and partial marketplace mutation exceptions that preserve external listing/product IDs after create succeeds but activation/publication fails.

### 3. CI Format Gate — Done 2026-05-07

`ruff format --check src/ tests/` previously reported files needing formatting.

**Acceptance:**

- `uv run ruff format --check src/ tests/` passes locally before pushing/redeploying.

### 4. Missing Running Processes — Code Done 2026-05-07, Docker Proof Pending

Queue consumer and Telegram bot now have runnable long-running service entrypoints and Compose wiring.

**Acceptance:**

- Docker Compose includes supervised queue worker and Telegram bot services, or explicit run commands with restart behavior.
- Deploy smoke verifies both are reachable or visibly healthy.
- Queue worker dispatches concept-ingest messages to workflow start idempotently.

**Implemented:** `pod.queue.worker`, guarded `pod.approval.bot` CLI, Compose `workers` profile, deploy workflow starts worker profile, deploy smoke checks worker services, ElasticMQ config bootstraps `concept_ingest.fifo` + DLQ, and queue messages carry stable workflow start idempotency keys.

## P1 Product Readiness

### 5. Daisy Approval Packet

Telegram currently shows too little. Daisy needs one compact decision packet, not raw internals.

**Packet should include:**

- title, product type, price, marketplace target
- preview/mockup
- tags and SEO title
- policy/audit summary with warnings/blockers
- owner-edit diff and questions
- confidence/risk notes
- evidence readiness
- recommended action and why

**Acceptance:**

- Telegram approval prompt includes the same canonical packet used by sidecar/operator lookup.
- Owner edit resubmission shows diff and refreshed policy/audit result.

### 6. Replace Queue With Real Defer / Needs Edits

Current `Queue` maps back to `approval_requested` with no durable meaning.

**Acceptance:**

- Add `needs_edits` or `snoozed` semantics with reason, actor, and optional reminder time.
- Operator filters can show pending, deferred, blocked, resume-failed, and recovery-required items.

### 7. Operator Cockpit

Telegram can remain the lightweight owner channel, but ops needs a cockpit view.

**Minimum viable cockpit:**

- approval inbox
- packet detail
- owner edit draft flow
- resume outbox failures
- blocked/recovery-required listings
- deploy/live launch checklist
- evidence bundle status

## P1 Ops / Release Readiness

### 8. Docker + Self-Hosted Runner Proof

Current deploy path is written but not proven on this shell because Docker is unavailable.

**Acceptance:**

- On target host: compose build/up, Alembic upgrade, services healthy, deploy smoke passes.
- Self-hosted runner labeled `self-hosted,pod-local` is registered and can run CI + manual deploy.
- Required GitHub secrets are documented and present.

### 9. Rollback and Recovery Runbook

**Needed:**

- pre-deploy DB backup
- restore drill
- migration rollback criteria
- failed deploy rollback
- marketplace-mutated/evidence-failed recovery procedure
- `publish_recovery_required` operator playbook

### 10. Credential Smokes

Run in draft/sandbox mode first.

**Smokes:**

- Telegram send + callback dispatch
- R2 put/get/readback
- Etsy draft listing preflight with taxonomy/shipping/image prerequisites
- Printify image upload + variant/placeholder validation
- Shopify publication ID validation and channel availability

## P2 Operator Intelligence

### 11. Finish Sidecar Truthfulness

Still incomplete:

- `cost_summary`
- `audit_tail`
- `listing_quality_audit`
- DLQ depth/age in `queue_stats`

**Acceptance:**

- Tools use live DB/log/queue data or return explicit unavailable/stub metadata.
- No tool returns fake healthy, fake empty, or fake cost values.

### 12. Real Hermes Tool Executors

The executor can register real implementations, but many tools still use stubs.

**Next tools:**

- read-only `pg_query`
- `redis_check`
- queue inspect / DLQ read
- evidence completeness
- audit tail

Keep destructive tools out of the sidecar unless they are confirm-gated and audited.

## Suggested Execution Order

1. **Docker target-host proof:** compose with `--profile workers`, migrations through `0007`, deploy smoke, self-hosted runner.
2. **Daisy approval packet:** canonical packet schema, richer Telegram message, owner-edit diff.
3. **Defer/needs-edits semantics:** replace ambiguous `Queue`.
4. **Rollback/recovery runbooks:** backup/restore, failed deploy, `publish_recovery_required`.
5. **Credential smokes:** Telegram/R2/Etsy/Printify/Shopify in draft mode.
6. **Operator cockpit:** approval inbox + recovery/resume failure views.
7. **Live telemetry:** cost/audit/listing quality/DLQ tools and alerts.
8. **Live pilot:** one real draft listing path, no auto-active publish until the smoke results are boring.

## PM Notes

- For first launch, optimize for Daisy being confident, not for full autonomy.
- Default live marketplace behavior should be draft-first.
- “Autopilot” should mean the system prepares and proves the packet; Daisy still gives the final go/no-go until live smokes are boring.
- Do not add more agents until Docker target-host proof and live smokes exist. The boring plumbing is the product now.
