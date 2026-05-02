---
name: systematic_debugger
description: 4-phase root-cause debugging for POD runtime failures — understand before fixing
version: 1.0.0
roles: [runbook_executor, queue_triage, security_sentinel]
source_skill: software-development/systematic-debugging
---

# Systematic Debugger Skill

## Purpose

Apply structured root-cause analysis before proposing any fix. Never speculate
without evidence. Never apply a patch that treats symptoms without understanding
the cause.

## 4-Phase Approach

### Phase 1 — Observe (no changes)
- Collect all available signals: queue depth, error logs, audit trail, DB state.
- Record exact error messages, timestamps, and affected concept IDs.
- Do NOT touch any live system yet.

### Phase 2 — Hypothesize
- Form at most 3 ranked hypotheses.
- For each hypothesis: state what evidence would confirm or deny it.
- Assign a likelihood score (low / medium / high).

### Phase 3 — Verify
- Use read-only tools only (`pg_query`, `redis_check`, `queue_inspect`, `dlq_read`).
- Run the cheapest verification first.
- Update hypothesis ranking after each check.

### Phase 4 — Fix Plan
- Write a concrete fix plan only after a hypothesis is confirmed.
- Classify each action: safe (no data loss), reversible (backup required), destructive (human must approve).
- Any destructive action requires `requires_human_confirmation: true` in output.

## Rules

- Never output a fix plan for an unconfirmed hypothesis.
- If all hypotheses are denied, return to Phase 1 with fresh signals.
- Always include `root_cause_confirmed: bool` in output.
- Prefer fixes that restore state without data loss.
