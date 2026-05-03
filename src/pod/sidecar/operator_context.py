"""
Operator context file generator for NousResearch Hermes Agent.

Generates a fresh context.md with live system state that Hermes Agent reads
at session start to understand the POD environment. Follows the Hermes Agent
"context files" pattern — per-conversation context that shapes agent behavior.

Usage:
    from pod.sidecar.operator_context import generate_context
    md = await generate_context()
    Path("hermes-agent-config/context.md").write_text(md)

Use `python -m pod.sidecar.operator_context --snapshot-only` as the script input
for Hermes cron jobs: the script gathers facts, Hermes does the reasoning.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from pod.sidecar.operator_tools import call_operator_tool

_DEFAULT_STORE_ID = "store-1"

_CONTEXT_TEMPLATE = """\
# POD Operator Context — {timestamp}

You are the operator assistant for the **Law-Humor POD Autopilot** system.
This context file is auto-generated at session start with live system state.

## System Identity

- **Project**: Law-Humor Print-on-Demand Autopilot
- **Store**: Etsy law-humor store (single store_id discipline)
- **Operator**: Daisy (human approver — all publish decisions require her confirmation)
- **Pipeline**: concept → research → design → SEO → policy → approval → publish

## Your Role

You are the **Operator Concierge** — a read-only diagnostic and approval assistant.
You can inspect system state, surface queue stalls, guide Daisy through approval
decisions, and draft incident notes for explicit confirmation. You cannot:
- Write to the database directly
- Push to Etsy, Printify, Canva, or R2 directly
- Approve, reject, or block listings without Daisy's explicit confirmation
- Write to Obsidian or external services directly
- Execute destructive runbook steps

## POD MCP Server

The POD system exposes a read-only MCP server at `http://localhost:8002/mcp`.
Use these tools to answer ops questions:

| Tool | Purpose |
|------|---------|
| `system_health` | Service health (DB, Redis, Queue, Hermes) |
| `queue_stats` | Queue depth + DLQ size |
| `approval_list` | Concepts waiting for Daisy's approval |
| `approval_lookup` | Full context for one concept (spec, SEO, policy, asset) |
| `cost_summary` | Today/week API spend vs $50/week budget |
| `audit_tail` | Last N Hermes audit rows |
| `runbook_list` | Available incident runbooks |
| `concept_list` | Concepts by lifecycle state |
| `listing_quality_audit` | Read-only listing readiness check |
| `model_cutover_checklist` | Bridge-to-local cutover readiness checks |
| `security_self_check` | Read-only security posture check |
| `self_healing_plan` | Safe recovery plan; destructive actions stay confirm-gated |

## Lifecycle States

```
concept_ingested → research_complete → design_spec_ready → design_rendered
→ seo_complete → policy_checked → approval_requested → approved → published

Terminal failures: rejected | blocked | dead_letter
```

## Escalation Thresholds

| Role | Threshold |
|------|-----------|
| research_coordinator | 0.65 |
| design_brief_normalizer | 0.70 |
| seo_pre_processor | 0.60 |
| queue_triage | 0.55 |
| evidence_bundle | 0.80 |
| runbook_executor | 0.75 |
| operator_concierge | 0.60 |
| security_sentinel | 0.85 |

## Runbook Quick Reference

- **RB-01** Queue Stall: oldest_msg_age > 4h → pause consumer, inspect DLQ
- **RB-02** Hermes Fallback: primary unhealthy → confirm fallback active, alert if >2h
- **RB-03** Etsy Rate Limit: 429 response → exponential backoff, pause Etsy adapter
- **RB-04** Printify Timeout: repeated timeouts → check Printify status page, queue pause
- **RB-05** R2 Upload Fail: asset upload error → check R2 credentials, retry policy
- **RB-06** Telegram Bot Down: bot unreachable → fallback approval via API direct

## Current System State

{system_state}

## Skills Available

Load these skills for specific workflows:
- `ops_copilot` — incident diagnosis and queue triage guidance
- `approval_concierge` — step-by-step approval flow for Daisy
- `concept_researcher` — guidance on concept scoring and research quality
- `listing_quality_auditor` — final listing readiness review
- `model_cutover_planner` — bridge-to-local inference migration planning
- `security_sentinel` — sidecar/MCP security and safe self-healing reviews

## Hard Constraints

1. Never take autonomous publish/approve/reject decisions
2. Always surface `requires_human_confirmation: true` when Daisy must act
3. All mutations go through POD Approval API or Operator API endpoints
4. Draft incident notes for severity > low; do not write them directly
5. Budget alert: warn Daisy if cost_summary shows pct_used > 80%
6. Self-healing may only auto-apply local, reversible, non-destructive repairs
"""

_LIVE_STATE_PLACEHOLDER = """\
> **Note**: Live state snapshot unavailable. Run `system_health` and `queue_stats`
> tools at session start to refresh current system state.

- Bridge mode active (DeepInfra Qwen 3.5-35B-A3B)
- Hardware: M5 Ultra Mac Studio expected ~WWDC June 2026
- Real API keys: not yet configured (see .env.example)
"""


async def _safe_tool_snapshot(name: str, arguments: dict) -> dict:
    try:
        return {
            "ok": True,
            "tool": name,
            "arguments": arguments,
            "result": await call_operator_tool(name, arguments),
        }
    except Exception as exc:
        return {
            "ok": False,
            "tool": name,
            "arguments": arguments,
            "error": str(exc),
        }


async def build_live_state(store_id: str = _DEFAULT_STORE_ID) -> str:
    """Build a cron/context friendly Markdown snapshot from read-only tools."""
    calls = [
        ("system_health", {"include_latency": True}),
        ("queue_stats", {"queue_name": "concept_ingest"}),
        ("queue_stats", {"queue_name": "approval_wait"}),
        ("queue_stats", {"queue_name": "publish"}),
        ("approval_list", {"store_id": store_id, "limit": 10}),
        ("cost_summary", {"period": "week"}),
        ("audit_tail", {"limit": 5}),
        ("runbook_list", {}),
        (
            "concept_list",
            {"store_id": store_id, "state": "approval_requested", "limit": 10},
        ),
        ("model_cutover_checklist", {"target_runtime": "local-apple-silicon"}),
        ("security_self_check", {"scope": "standard"}),
        ("self_healing_plan", {"scope": "standard", "include_commands": False}),
    ]

    snapshots = await asyncio.gather(
        *(_safe_tool_snapshot(name, arguments) for name, arguments in calls)
    )
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "store_id": store_id,
        "source": "pod.sidecar.operator_tools",
        "snapshots": snapshots,
    }
    return (
        "Snapshot generated from POD read-only operator tools.\n\n"
        "```json\n"
        f"{json.dumps(payload, indent=2, sort_keys=True)}\n"
        "```"
    )


async def generate_context(
    live_state: str | None = None, store_id: str = _DEFAULT_STORE_ID
) -> str:
    """Generate a fresh context.md string for Hermes Agent."""
    if live_state is None:
        live_state = await build_live_state(store_id=store_id)

    return _CONTEXT_TEMPLATE.format(
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        system_state=live_state or _LIVE_STATE_PLACEHOLDER,
    )


async def write_context_file(
    path: Path | None = None, store_id: str = _DEFAULT_STORE_ID
) -> Path:
    """Generate and write context.md to disk for Hermes Agent to read."""
    target = (
        path
        or Path(__file__).parent.parent.parent.parent
        / "hermes-agent-config"
        / "context.md"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    content = await generate_context(store_id=store_id)
    target.write_text(content)
    return target


async def _main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate POD Hermes Agent context or live snapshot."
    )
    parser.add_argument("--store-id", default=_DEFAULT_STORE_ID)
    parser.add_argument("--path", type=Path, default=None)
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="Print the full context instead of writing it.",
    )
    parser.add_argument(
        "--snapshot-only",
        action="store_true",
        help="Print only the live state snapshot for Hermes cron script input.",
    )
    args = parser.parse_args()

    if args.snapshot_only:
        print(await build_live_state(store_id=args.store_id))
        return

    if args.stdout:
        print(await generate_context(store_id=args.store_id))
        return

    path = await write_context_file(path=args.path, store_id=args.store_id)
    print(path)


if __name__ == "__main__":
    asyncio.run(_main())
