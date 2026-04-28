# RB-02: Approval Queue Stalled

**Trigger:** approval_wait depth >5 AND oldest >24h (Alert A1)
**Owner:** ApprovalSurface

## Auto-executable steps
1. Re-send Telegram nudge to Daisy: `POST /approvals/{oldest_id}/nudge`
2. Surface oldest 5 items in dashboard: `GET /dashboard/queue?sort=age&limit=5`

## Human-required steps
- Daisy reviews each item and decides: /approve, /reject, /block, or /queue-pause
