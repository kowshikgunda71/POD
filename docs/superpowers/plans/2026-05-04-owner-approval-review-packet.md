# Owner Approval Review Packet Plan

**Date:** 2026-05-04
**Status:** Implemented

## Scope

- In: workflow metadata persistence, operator approval review packet, tests/docs.
- Out: new UI, Shopify API adapter, pricing/profit engine, real marketplace publish.

## Finding

The operator tool `approval_lookup` promised full approval context, but `GET /operator/approvals/{concept_id}` returned only the raw approval row. Daisy or any Etsy/Shopify-style owner still had to chase preview, SEO, policy, audit, and workflow state elsewhere before making a publish decision.

## Fix

- Persist compact workflow context into `listings.metadata` after every node.
- Enrich approval lookup with a review packet:
  - preview URL
  - listing title/tags
  - product type/template
  - policy decision/rationale
  - audit readiness
  - detected risks
  - recommended owner action
- Include packet summaries in pending approval list.

## Verification

- `uv run pytest`: 98 passed.
- `uv run ruff check src/ tests/`: passed.
- `uv run ruff format --check src/ tests/`: passed.
- `uv run pyright src/`: still reports the known baseline 29 errors.

## Follow-up Implementation: Agentic Owner Edit Drafts

Added after the initial review-packet implementation:

- `owner_edit_drafts` table and migration `0003_add_owner_edit_drafts`.
- `POST /operator/approvals/{concept_id}/edit-draft`.
- `POST /operator/approvals/{concept_id}/edit-draft/{draft_id}/submit`.
- Optional Hermes `operator_concierge` assist that proposes a conservative patch.
- Manual patch wins over agent patch.
- Submitted draft refreshes deterministic policy/audit context and returns a revised review packet.

Updated verification:

- `uv run pytest`: 101 passed.
- `uv run ruff check src/ tests/ migrations/versions/0003_add_owner_edit_drafts.py`: passed.
- `uv run ruff format --check src/ tests/ migrations/versions/0003_add_owner_edit_drafts.py`: passed.
- `uv run alembic history`: `0003_add_owner_edit_drafts` appears as head.
- `uv run pyright src/`: still reports the known baseline 29 errors.
