# Flow Reliability Hardening Plan

**Date:** 2026-05-03
**Status:** Implemented

## Scope

- In: approval delivery truth, approval decision retry/idempotency, publish/evidence truth, tests/docs.
- Out: marketplace publisher implementation, Docker smoke, pyright baseline cleanup.

## Findings

1. `approval_node` could catch delivery errors and still mark state `approval_requested`, creating a fake approval with no usable approval row or Telegram prompt.
2. Approval decisions committed before workflow resume; if resume failed, a retry could be blocked by the pending-only decision guard.
3. `publish_node` caught evidence bundle failure and still marked the listing `published` with `evidence_bundle_id=None`.

## Fixes

- Approval delivery now fails loud into `dead_letter` when delivery config is missing or `/approvals/send` fails.
- Approval decisions are idempotent for the same terminal decision, so retrying an approve/reject/block callback can resume the workflow again.
- Conflicting repeated approval decisions return `409`.
- Evidence bundle failure now stops publish with `dead_letter` and an explicit error.

## Verification

- `uv run pytest`: 95 passed.
- `uv run ruff check src/ tests/`: passed.
- `uv run ruff format --check src/ tests/`: passed.
- `uv run pyright src/`: still reports the known baseline, now 29 errors.
