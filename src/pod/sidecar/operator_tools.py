"""
Shared operator tool catalog and handlers.

Both the MCP server and in-process Hermes operator_concierge use this module so
tool schemas and development-safe handlers cannot drift apart.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import boto3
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
    {
        "name": "create_owner_edit_draft",
        "description": (
            "Create an owner edit draft for a concept pending approval. "
            "Proposes title/tag/design changes; optionally uses Hermes agent assist. "
            "Returns draft with diff and review packet. "
            "Requires human review before submitting."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "concept_id": {"type": "string"},
                "edit_intent": {
                    "type": "string",
                    "description": "Human-readable description of what to change",
                },
                "manual_patch": {
                    "type": "object",
                    "description": "Explicit metadata fields to override",
                },
                "agent_assist": {"type": "boolean", "default": True},
                "requested_by": {"type": "string"},
            },
            "required": ["concept_id", "edit_intent", "requested_by"],
        },
    },
    {
        "name": "submit_owner_edit_draft",
        "description": (
            "Submit an approved owner edit draft to reset the approval cycle. "
            "Requires human confirmation before calling."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "concept_id": {"type": "string"},
                "draft_id": {"type": "string"},
                "submitted_by": {"type": "string"},
            },
            "required": ["concept_id", "draft_id", "submitted_by"],
        },
    },
]


def _load_settings():
    from pod.config import Settings

    return Settings()  # pyright: ignore[reportCallIssue]


async def _ready_probe(
    client: httpx.AsyncClient,
    *,
    service: str,
    base_url: str,
    headers: dict[str, str],
    include_latency: bool,
) -> dict[str, Any]:
    url = f"{base_url.rstrip('/')}/ready"
    started = time.perf_counter()
    try:
        resp = await client.get(url, headers=headers)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        payload: Any
        try:
            payload = resp.json()
        except ValueError:
            payload = {"body": resp.text[:500]}
        result = {
            "service": service,
            "url": url,
            "status": "up" if resp.status_code == 200 else "not_ready",
            "http_status": resp.status_code,
            "payload": payload,
        }
        if include_latency:
            result["latency_ms"] = elapsed_ms
        return result
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        result: dict[str, Any] = {
            "service": service,
            "url": url,
            "status": "unreachable",
            "error_type": type(exc).__name__,
            "message": str(exc),
        }
        if include_latency:
            result["latency_ms"] = elapsed_ms
        return result


async def _handle_system_health(args: dict) -> dict:
    include_latency = bool(args.get("include_latency"))
    try:
        settings = _load_settings()
    except Exception as exc:
        return {
            "status": "unavailable",
            "services": {},
            "error_type": type(exc).__name__,
            "message": str(exc),
        }

    headers = {"X-Token": settings.internal_api_token}
    endpoints = {
        "approval_api": settings.approval_api_url,
        "workflow_runner": settings.workflow_runner_api_url,
        "hermes_api": getattr(settings, "hermes_api_url", "http://localhost:8002"),
    }
    async with httpx.AsyncClient(timeout=5.0) as client:
        checks = await asyncio.gather(
            *(
                _ready_probe(
                    client,
                    service=name,
                    base_url=base_url,
                    headers=headers,
                    include_latency=include_latency,
                )
                for name, base_url in endpoints.items()
            )
        )

    service_statuses = {check["service"]: check["status"] for check in checks}
    healthy = all(status == "up" for status in service_statuses.values())
    result: dict[str, Any] = {
        "status": "healthy" if healthy else "degraded",
        "services": service_statuses,
        "checks": checks,
        "source": "live_readiness_endpoints",
    }
    if include_latency:
        result["latency_ms"] = {
            check["service"]: check.get("latency_ms") for check in checks
        }
    return result


async def _handle_queue_stats(args: dict) -> dict:
    try:
        settings = _load_settings()
    except Exception as exc:
        return {
            "status": "unavailable",
            "queue": args.get("queue_name", "default"),
            "error_type": type(exc).__name__,
            "message": str(exc),
        }

    queue_url = settings.sqs_queue_url
    queue_name = args.get("queue_name") or "default"
    if not queue_url:
        return {
            "status": "unavailable",
            "queue": queue_name,
            "reason": "sqs_queue_url is not configured",
        }

    def _fetch_attributes() -> dict[str, Any]:
        parsed = urlparse(queue_url)
        client_kwargs = {
            "region_name": settings.aws_region,
            "aws_access_key_id": settings.aws_access_key_id or None,
            "aws_secret_access_key": settings.aws_secret_access_key or None,
        }
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            client_kwargs["endpoint_url"] = f"{parsed.scheme}://{parsed.netloc}"
        sqs = boto3.client("sqs", **client_kwargs)
        return sqs.get_queue_attributes(
            QueueUrl=queue_url,
            AttributeNames=[
                "ApproximateNumberOfMessages",
                "ApproximateNumberOfMessagesNotVisible",
                "ApproximateNumberOfMessagesDelayed",
            ],
        )["Attributes"]

    try:
        attrs = await asyncio.to_thread(_fetch_attributes)
    except Exception as exc:
        return {
            "status": "unavailable",
            "queue": queue_name,
            "queue_url": queue_url,
            "error_type": type(exc).__name__,
            "message": str(exc),
        }

    return {
        "status": "ok",
        "queue": queue_name,
        "queue_url": queue_url,
        "pending": int(attrs.get("ApproximateNumberOfMessages", 0)),
        "processing": int(attrs.get("ApproximateNumberOfMessagesNotVisible", 0)),
        "delayed": int(attrs.get("ApproximateNumberOfMessagesDelayed", 0)),
        "dlq": None,
        "source": "sqs_queue_attributes",
    }


def _operator_api_headers() -> dict[str, str]:
    try:
        return {"X-Token": _load_settings().internal_api_token}
    except Exception:
        return {}


def _operator_api_base() -> str:
    try:
        return _load_settings().approval_api_url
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
    except Exception as exc:
        return {
            "status": "unavailable",
            "pending_approvals": None,
            "total": None,
            "store_id": store_id,
            "error_type": type(exc).__name__,
            "message": str(exc),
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
    except Exception as exc:
        return {
            "concept_id": concept_id,
            "status": "unavailable",
            "design_spec": None,
            "seo_data": None,
            "policy_decision": None,
            "asset_preview_url": None,
            "error_type": type(exc).__name__,
            "message": str(exc),
        }


async def _handle_cost_summary(args: dict) -> dict:
    return {
        "status": "unavailable",
        "period": args.get("period", "today"),
        "today_usd": None,
        "week_usd": None,
        "budget_usd": None,
        "budget_remaining_usd": None,
        "pct_used": None,
        "reason": "cost telemetry is not wired yet",
    }


async def _handle_audit_tail(_args: dict) -> dict:
    return {
        "status": "unavailable",
        "rows": None,
        "count": None,
        "reason": "audit log reader is not wired yet",
    }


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
    except Exception as exc:
        return {
            "status": "unavailable",
            "concepts": None,
            "total": None,
            "state": state,
            "store_id": store_id,
            "error_type": type(exc).__name__,
            "message": str(exc),
        }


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


async def _handle_create_owner_edit_draft(args: dict) -> dict:
    concept_id = args.get("concept_id", "")
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{_operator_api_base()}/operator/approvals/{concept_id}/edit-draft",
                json={
                    "edit_intent": args.get("edit_intent", ""),
                    "manual_patch": args.get("manual_patch", {}),
                    "agent_assist": args.get("agent_assist", True),
                    "requested_by": args.get("requested_by", ""),
                },
                headers=_operator_api_headers(),
            )
            if resp.status_code == 404:
                return {"concept_id": concept_id, "status": "not_found"}
            if resp.status_code == 409:
                return {
                    "concept_id": concept_id,
                    "status": "conflict",
                    "detail": resp.json().get("detail"),
                }
            resp.raise_for_status()
            return {**resp.json(), "requires_human_confirmation": True}
    except Exception as exc:
        return {
            "concept_id": concept_id,
            "status": "unavailable",
            "requires_human_confirmation": True,
            "error_type": type(exc).__name__,
            "message": str(exc),
        }


async def _handle_submit_owner_edit_draft(args: dict) -> dict:
    concept_id = args.get("concept_id", "")
    draft_id = args.get("draft_id", "")
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{_operator_api_base()}/operator/approvals/{concept_id}/edit-draft/{draft_id}/submit",
                json={"submitted_by": args.get("submitted_by", "")},
                headers=_operator_api_headers(),
            )
            if resp.status_code == 404:
                return {
                    "concept_id": concept_id,
                    "draft_id": draft_id,
                    "status": "not_found",
                }
            if resp.status_code == 409:
                return {
                    "concept_id": concept_id,
                    "draft_id": draft_id,
                    "status": "conflict",
                    "detail": resp.json().get("detail"),
                }
            resp.raise_for_status()
            return resp.json()
    except Exception as exc:
        return {
            "concept_id": concept_id,
            "draft_id": draft_id,
            "status": "unavailable",
            "requires_human_confirmation": True,
            "error_type": type(exc).__name__,
            "message": str(exc),
        }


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
    "create_owner_edit_draft": _handle_create_owner_edit_draft,
    "submit_owner_edit_draft": _handle_submit_owner_edit_draft,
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
