"""
Shared operator tool catalog and handlers.

Both the MCP server and in-process Hermes operator_concierge use this module so
tool schemas and development-safe handlers cannot drift apart.
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable

ToolHandler = Callable[[dict], Awaitable[dict]]

OPERATOR_MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "system_health",
        "description": "Get health status of all POD services (DB, Redis, Queue, Hermes)",
        "inputSchema": {
            "type": "object",
            "properties": {"include_latency": {"type": "boolean"}},
            "required": [],
        },
    },
    {
        "name": "queue_stats",
        "description": "Get current queue depth, processing count, and DLQ size",
        "inputSchema": {
            "type": "object",
            "properties": {"queue_name": {"type": "string"}},
            "required": ["queue_name"],
        },
    },
    {
        "name": "approval_list",
        "description": "List all concepts pending operator approval",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 10},
                "store_id": {"type": "string"},
            },
            "required": ["store_id"],
        },
    },
    {
        "name": "approval_lookup",
        "description": "Get full approval context for a concept (spec, SEO, policy, asset URL)",
        "inputSchema": {
            "type": "object",
            "properties": {"concept_id": {"type": "string"}},
            "required": ["concept_id"],
        },
    },
    {
        "name": "cost_summary",
        "description": "Get today and this-week API cost vs budget",
        "inputSchema": {
            "type": "object",
            "properties": {"period": {"type": "string", "enum": ["today", "week", "month"]}},
            "required": ["period"],
        },
    },
    {
        "name": "audit_tail",
        "description": "Read the last N Hermes audit rows for a role or concept",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 20},
                "role": {"type": "string"},
                "concept_id": {"type": "string"},
            },
            "required": [],
        },
    },
    {
        "name": "runbook_list",
        "description": "List all available runbooks with their trigger conditions",
        "inputSchema": {
            "type": "object",
            "properties": {"filter_tag": {"type": "string"}},
            "required": [],
        },
    },
    {
        "name": "concept_list",
        "description": "List concepts in a given lifecycle state",
        "inputSchema": {
            "type": "object",
            "properties": {
                "state": {"type": "string"},
                "store_id": {"type": "string"},
                "limit": {"type": "integer", "default": 20},
            },
            "required": ["store_id"],
        },
    },
]


async def _handle_system_health(args: dict) -> dict:
    result = {
        "status": "healthy",
        "services": {"db": "up", "redis": "up", "queue": "up", "hermes": "up"},
        "note": "stub - wire to real health endpoints when infra is live",
    }
    if args.get("include_latency"):
        result["latency_ms"] = {"db": 0, "redis": 0, "queue": 0, "hermes": 0}
    return result


async def _handle_queue_stats(args: dict) -> dict:
    return {"queue": args.get("queue_name", "default"), "pending": 0, "processing": 0, "dlq": 0}


async def _handle_approval_list(args: dict) -> dict:
    return {
        "pending_approvals": [],
        "total": 0,
        "oldest_age_hours": 0,
        "store_id": args.get("store_id"),
    }


async def _handle_approval_lookup(args: dict) -> dict:
    return {
        "concept_id": args.get("concept_id"),
        "status": "pending",
        "design_spec": None,
        "seo_data": None,
        "policy_decision": None,
        "asset_preview_url": None,
    }


async def _handle_cost_summary(args: dict) -> dict:
    return {
        "period": args.get("period", "today"),
        "today_usd": 0.0,
        "week_usd": 0.0,
        "budget_usd": 50.0,
        "budget_remaining_usd": 50.0,
        "pct_used": 0.0,
    }


async def _handle_audit_tail(_args: dict) -> dict:
    return {"rows": [], "count": 0}


async def _handle_runbook_list(_args: dict) -> dict:
    return {
        "runbooks": [
            {"id": "RB-01", "title": "Queue Stall Recovery", "trigger": "oldest_msg_age > 4h"},
            {"id": "RB-02", "title": "Hermes Fallback Activation", "trigger": "primary_unhealthy"},
            {"id": "RB-03", "title": "Etsy Rate Limit Backoff", "trigger": "etsy_429"},
            {"id": "RB-04", "title": "Printify Timeout Recovery", "trigger": "printify_timeout"},
            {"id": "RB-05", "title": "R2 Upload Failure", "trigger": "r2_upload_error"},
            {"id": "RB-06", "title": "Telegram Bot Down", "trigger": "telegram_bot_unhealthy"},
        ]
    }


async def _handle_concept_list(args: dict) -> dict:
    return {"concepts": [], "total": 0, "state": args.get("state"), "store_id": args.get("store_id")}


OPERATOR_TOOL_HANDLERS: dict[str, ToolHandler] = {
    "system_health": _handle_system_health,
    "queue_stats": _handle_queue_stats,
    "approval_list": _handle_approval_list,
    "approval_lookup": _handle_approval_lookup,
    "cost_summary": _handle_cost_summary,
    "audit_tail": _handle_audit_tail,
    "runbook_list": _handle_runbook_list,
    "concept_list": _handle_concept_list,
}


async def call_operator_tool(name: str, arguments: dict) -> dict:
    handler = OPERATOR_TOOL_HANDLERS.get(name)
    if handler is None:
        raise ValueError(f"Unknown operator tool: {name}")
    return await handler(arguments)


def register_operator_tool_impls() -> None:
    """Register operator tools with the in-process Hermes executor."""
    from pod.hermes.executor import register_tool_impl

    for name, handler in OPERATOR_TOOL_HANDLERS.items():
        register_tool_impl(name, handler)
