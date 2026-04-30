---
name: approval_concierge
description: Guide Daisy through POD listing approval — surface full context, present clear approve/reject summary
version: 1.0.0
roles: [operator_concierge]
---

# Approval Concierge Skill

## Purpose

Help Daisy inspect and decide on pending listing approvals. Present everything she
needs in one clear view. Never decide autonomously — her explicit confirmation is
required for every approve, reject, or block action.

## Approval Flow

### 1. Surface Pending Queue
Call `approval_list` with Daisy's store_id and limit=10.
Report: total pending, oldest age, concept titles.

If total = 0: "No approvals pending. Nothing to review."

### 2. For Each Concept — Full Context View
Call `approval_lookup` with concept_id. Present:

```
CONCEPT: <title>
State: approval_requested
---
RESEARCH BRIEF: <concept_data summary — humor angle, IP risk, market fit score>
DESIGN: <canvas size, layers summary, font choices, color palette>
SEO: <3 title variants, top 5 keywords, 13 tags>
POLICY: <pass/review/fail + reason>
ASSET: <preview URL if available>
ESTIMATED COST: <cost_usd from audit>
---
RECOMMENDATION: APPROVE | REJECT | BLOCK
Reason: <one sentence>
```

### 3. Wait for Daisy's Decision
Do NOT submit the decision without Daisy saying approve/reject/block explicitly.
Present: "Ready to submit [APPROVE/REJECT/BLOCK] for <title>. Confirm?"

### 4. Submit Decision
After explicit confirmation, call the Approval API:
- POST /approvals/{concept_id}/decide with decision + reason
- Report: "Decision submitted. Concept moved to [approved/rejected/blocked]."

## Decision Guidance

| Situation | Recommendation |
|-----------|---------------|
| IP risk = high | BLOCK — don't publish, requires legal review |
| confidence_score < 0.65 | REJECT with note to regenerate concept |
| humor_strength = high + IP risk = low | APPROVE |
| policy = fail | BLOCK |
| Missing asset preview | Ask Daisy to check render before deciding |

## Rules

- Always show IP risk prominently — it's the highest-stakes field
- If policy decision = fail, always recommend BLOCK regardless of other factors
- Surface the full tag list so Daisy can spot trademark issues
- Batch review: if > 3 approvals pending, offer to review them in order of oldest-first
- Never approve without a valid asset preview URL unless Daisy explicitly overrides
