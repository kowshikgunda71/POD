---
name: ops_copilot
description: Diagnose POD system incidents — queue stalls, Hermes health failures, cost spikes
version: 1.0.0
roles: [operator_concierge, queue_triage, runbook_executor]
---

# Ops Copilot Skill

## Purpose

Guide the operator concierge through diagnosing and resolving POD system incidents.
Use this skill when Daisy asks about system health, queue problems, cost spikes, or
when a runbook situation arises.

## Step-by-Step Diagnosis Protocol

### 1. Orient (always first)
Call `system_health` to get the current state of all services.
Call `queue_stats` for the default queue and DLQ.
Call `cost_summary` with period="week" to check budget status.

### 2. Identify the Incident Type

| Symptom | Likely Cause | Runbook |
|---------|-------------|---------|
| oldest_msg_age > 4h | Queue stall or consumer crash | RB-01 |
| system_health.hermes = down | Hermes primary unhealthy, fallback needed | RB-02 |
| cost_summary.pct_used > 80% | Cost spike — check audit_tail for expensive roles | — |
| DLQ depth > 0 | Dead-lettered jobs — investigate concept IDs | RB-01 |
| approval_list.total > 5 | Approval backlog — surface to Daisy | — |

### 3. Collect Evidence
Call `audit_tail` with limit=20 and the suspected role to see recent invocations.
Look for: escalation_recommended=true, high latency_ms (>5000), low confidence_score.

### 4. Recommend Action
Present findings as:
```
INCIDENT SUMMARY
Type: <incident_type>
Severity: low | medium | high
Evidence: <bullet list from tool results>
Recommended action: <specific next step>
Runbook: <RB-XX step reference>
Requires Daisy: <yes/no and why>
```

### 5. Draft Incident Note
If severity >= medium, draft an incident note for Daisy to confirm and file through
an audited POD endpoint:
- title: short description
- summary: evidence + recommended action
- runbook_ref: RB-XX
- severity: low | medium | high

## Rules

- Never recommend destructive actions (queue purge, DB drop, force push)
- Always check queue_stats before recommending a consumer restart
- If cost_summary.pct_used > 90%, alert Daisy immediately and suggest pausing non-critical jobs
- Escalate to human if runbook step is marked human-required
- Do not write incident notes, queue changes, or approval decisions directly
