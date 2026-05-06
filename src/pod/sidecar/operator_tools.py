"""
Shared operator tool catalog and handlers.

Both the MCP server and in-process Hermes operator_concierge use this module so
tool schemas and development-safe handlers cannot drift apart.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

import httpx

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
            "properties": {
                "period": {"type": "string", "enum": ["today", "week", "month"]}
            },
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
    {
        "name": "listing_quality_audit",
        "description": "Audit listing readiness using approval, SEO, policy, asset, and evidence context",
        "inputSchema": {
            "type": "object",
            "properties": {"concept_id": {"type": "string"}},
            "required": ["concept_id"],
        },
    },
    {
        "name": "model_cutover_checklist",
        "description": "Return bridge-to-local model cutover checks and rollback criteria",
        "inputSchema": {
            "type": "object",
            "properties": {"target_runtime": {"type": "string"}},
            "required": ["target_runtime"],
        },
    },
    {
        "name": "security_self_check",
        "description": "Run read-only security checks for POD sidecar, MCP, readiness, and logging surfaces",
        "inputSchema": {
            "type": "object",
            "properties": {"scope": {"type": "string", "default": "standard"}},
            "required": [],
        },
    },
    {
        "name": "self_healing_plan",
        "description": "Create a safe self-healing plan without applying destructive actions",
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "default": "standard"},
                "include_commands": {"type": "boolean", "default": True},
            },
            "required": [],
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
    return {
        "queue": args.get("queue_name", "default"),
        "pending": 0,
        "processing": 0,
        "dlq": 0,
    }


def _operator_api_headers() -> dict[str, str]:
    try:
        from pod.config import Settings

        return {"X-Token": Settings().internal_api_token}  # pyright: ignore[reportCallIssue]
    except Exception:
        return {}


def _operator_api_base() -> str:
    try:
        from pod.config import Settings

        return Settings().approval_api_url  # pyright: ignore[reportCallIssue]
    except Exception:
        return "http://localhost:8000"


async def _handle_approval_list(args: dict) -> dict:
    store_id = args.get("store_id", "")
    limit = args.get("limit", 20)
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                f"{_operator_api_base()}/operator/approvals",
                params={"store_id": store_id, "limit": limit},
                headers=_operator_api_headers(),
            )
            resp.raise_for_status()
            return resp.json()
    except Exception:
        return {
            "pending_approvals": [],
            "total": 0,
            "oldest_age_hours": 0,
            "store_id": store_id,
        }


async def _handle_approval_lookup(args: dict) -> dict:
    concept_id = args.get("concept_id", "")
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                f"{_operator_api_base()}/operator/approvals/{concept_id}",
                headers=_operator_api_headers(),
            )
            if resp.status_code == 404:
                return {"concept_id": concept_id, "status": "not_found"}
            resp.raise_for_status()
            return resp.json()
    except Exception:
        return {
            "concept_id": concept_id,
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
            {
                "id": "RB-01",
                "title": "Queue Stall Recovery",
                "trigger": "oldest_msg_age > 4h",
            },
            {
                "id": "RB-02",
                "title": "Hermes Fallback Activation",
                "trigger": "primary_unhealthy",
            },
            {"id": "RB-03", "title": "Etsy Rate Limit Backoff", "trigger": "etsy_429"},
            {
                "id": "RB-04",
                "title": "Printify Timeout Recovery",
                "trigger": "printify_timeout",
            },
            {"id": "RB-05", "title": "R2 Upload Failure", "trigger": "r2_upload_error"},
            {
                "id": "RB-06",
                "title": "Telegram Bot Down",
                "trigger": "telegram_bot_unhealthy",
            },
        ]
    }


async def _handle_concept_list(args: dict) -> dict:
    store_id = args.get("store_id", "")
    state = args.get("state")
    limit = args.get("limit", 20)
    try:
        params: dict = {"store_id": store_id, "limit": limit}
        if state:
            params["state"] = state
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                f"{_operator_api_base()}/operator/listings",
                params=params,
                headers=_operator_api_headers(),
            )
            resp.raise_for_status()
            data = resp.json()
            return {
                "concepts": data.get("listings", []),
                "total": data.get("total", 0),
                "state": state,
                "store_id": store_id,
            }
    except Exception:
        return {"concepts": [], "total": 0, "state": state, "store_id": store_id}


async def _handle_listing_quality_audit(args: dict) -> dict:
    return {
        "concept_id": args.get("concept_id"),
        "readiness": "needs_human_review",
        "summary": "Stub audit: live approval, SEO, policy, asset, and evidence context are not wired yet.",
        "blocking_issues": ["asset_preview_url unavailable in stub mode"],
        "warnings": [],
        "recommended_edits": [],
        "requires_human_confirmation": True,
    }


async def _handle_model_cutover_checklist(args: dict) -> dict:
    return {
        "target_runtime": args.get("target_runtime"),
        "cutover_stage": "baseline",
        "recommended_next_step": "Collect bridge-mode latency, cost, confidence, and JSON-validity baselines.",
        "checks_to_run": [
            "Run representative prompts for all Hermes roles",
            "Validate Pydantic/JSON output contracts",
            "Keep bridge provider configured as fallback",
            "Canary queue_triage and operator_concierge before publish-adjacent roles",
        ],
        "rollback_required": False,
        "requires_human_confirmation": True,
    }


async def _handle_security_self_check(args: dict) -> dict:
    from pod.security.self_check import security_self_check

    return await security_self_check(scope=args.get("scope", "standard"))


async def _handle_self_healing_plan(args: dict) -> dict:
    from pod.security.self_check import self_healing_plan

    return await self_healing_plan(
        scope=args.get("scope", "standard"),
        include_commands=args.get("include_commands", True),
    )


OPERATOR_TOOL_HANDLERS: dict[str, ToolHandler] = {
    "system_health": _handle_system_health,
    "queue_stats": _handle_queue_stats,
    "approval_list": _handle_approval_list,
    "approval_lookup": _handle_approval_lookup,
    "cost_summary": _handle_cost_summary,
    "audit_tail": _handle_audit_tail,
    "runbook_list": _handle_runbook_list,
    "concept_list": _handle_concept_list,
    "listing_quality_audit": _handle_listing_quality_audit,
    "model_cutover_checklist": _handle_model_cutover_checklist,
    "security_self_check": _handle_security_self_check,
    "self_healing_plan": _handle_self_healing_plan,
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
