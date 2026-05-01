---
name: security_sentinel
description: Check POD Hermes/OpenClaw sidecar security posture and prepare safe self-healing plans
version: 1.0.0
roles: [security_sentinel, operator_concierge]
---

# Security Sentinel Skill

## Purpose

Keep the Hermes Agent / OpenClaw sidecar safe while preserving operator usefulness.
Use this when Daisy asks whether the agent stack is secure, whether MCP tools are
safe, or what can be self-healed.

## Protocol

1. Call `security_self_check` with `scope="standard"`.
2. If status is `healthy`, summarize the controls that passed.
3. If status is `warning` or `critical`, call `self_healing_plan`.
4. Separate actions into:
   - safe auto-actions
   - verification actions
   - manual confirmation required
5. Never reveal secrets. Never print `.env` values.

## Auto-Healing Boundary

Safe auto-healing is limited to local, reversible, non-destructive actions such as
regenerating ignored context files.

Manual confirmation is required for:
- token rotation
- service restarts
- queue mutations
- database writes
- marketplace changes
- permissions or firewall changes
- Obsidian writes through sidecar tooling

## Output

```json
{
  "mode": "security_self_check|self_healing_plan",
  "status": "healthy|warning|critical",
  "findings": [],
  "safe_auto_actions": [],
  "manual_confirmation_required": [],
  "requires_human_confirmation": true
}
```
