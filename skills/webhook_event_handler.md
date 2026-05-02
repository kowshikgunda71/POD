---
name: webhook_event_handler
description: Handle Etsy and Printify webhook events to trigger agentic workflow runs without polling
version: 1.0.0
roles: [operator_concierge, queue_triage]
source_skill: devops/webhook-subscriptions
---

# Webhook Event Handler Skill

## Purpose

Respond to inbound Etsy and Printify webhooks by mapping event types to the
correct POD workflow action. This replaces polling loops with event-driven runs.

## Supported Event Types

### Etsy Events
| Event | `event_type` | Action |
|---|---|---|
| New order placed | `etsy.order.created` | trigger fulfillment check |
| Listing view spike | `etsy.stats.view_spike` | flag concept for trend_spotter |
| Listing sold | `etsy.transaction.created` | update listing state → `sold` |
| Listing deactivated | `etsy.listing.deactivated` | alert operator, check policy |
| Review posted | `etsy.review.created` | log sentiment signal |

### Printify Events
| Event | `event_type` | Action |
|---|---|---|
| Order sent to production | `printify.order.production` | log, no action |
| Order shipped | `printify.order.shipped` | update listing state → `shipped` |
| Order failed | `printify.order.failed` | alert operator, trigger runbook RB-04 |
| Product out of stock | `printify.product.out_of_stock` | alert, pause listing |

## Response Protocol

1. Parse `event_type` from webhook payload.
2. Look up action in the table above.
3. For alerts: call `slack_notify` with event summary.
4. For state changes: call `concept_list` to find affected concept, then
   queue a state update.
5. For unknown event types: log and return `{"handled": false, "reason": "unknown_event_type"}`.

## Output Contract

```json
{
  "event_type": "string",
  "handled": true,
  "action_taken": "string",
  "concept_id": "string|null",
  "requires_human_confirmation": false
}
```

## Rules

- Never modify listing state without confirming `concept_id` exists in DB.
- Order failures always require `requires_human_confirmation: true`.
- Never retry a failed order automatically — always surface to operator first.
