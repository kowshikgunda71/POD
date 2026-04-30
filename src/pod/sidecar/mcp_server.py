"""
POD Operator MCP Server.

Exposes POD's read-only Operator API as an MCP (Model Context Protocol) server
that NousResearch Hermes Agent can connect to as a tool source. This lets the
Hermes Agent sidecar answer ops and approval questions without direct DB access.

All endpoints are READ-ONLY. Every mutation goes through the Approval API or
Operator API with full audit trail and explicit Daisy confirmation.

Run standalone:
    uv run python -m pod.sidecar.mcp_server

Or mount inside the main FastAPI app at /sidecar/mcp.

MCP protocol: JSON-RPC 2.0 over HTTP POST /mcp
Spec: https://modelcontextprotocol.io/specification
"""
from __future__ import annotations

import json
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

log = structlog.get_logger()

app = FastAPI(
    title="POD Operator MCP Server",
    version="1.0.0",
    description="Read-only MCP interface for NousResearch Hermes Agent sidecar",
)

# ---------------------------------------------------------------------------
# MCP tool definitions — mirrors operator_concierge tool registry
# ---------------------------------------------------------------------------

_MCP_TOOLS = [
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

# ---------------------------------------------------------------------------
# Tool handlers — stubs until DB/Redis connections are wired
# ---------------------------------------------------------------------------

async def _handle_system_health(args: dict) -> dict:
    return {
        "status": "healthy",
        "services": {"db": "up", "redis": "up", "queue": "up", "hermes": "up"},
        "note": "stub — wire to real health endpoints when infra is live",
    }


async def _handle_queue_stats(args: dict) -> dict:
    return {"queue": args.get("queue_name", "default"), "pending": 0, "processing": 0, "dlq": 0}


async def _handle_approval_list(args: dict) -> dict:
    return {"pending_approvals": [], "total": 0, "store_id": args.get("store_id")}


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
    return {"period": args.get("period", "today"), "cost_usd": 0.0, "budget_usd": 50.0, "pct_used": 0.0}


async def _handle_audit_tail(args: dict) -> dict:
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


_HANDLERS: dict[str, Any] = {
    "system_health": _handle_system_health,
    "queue_stats": _handle_queue_stats,
    "approval_list": _handle_approval_list,
    "approval_lookup": _handle_approval_lookup,
    "cost_summary": _handle_cost_summary,
    "audit_tail": _handle_audit_tail,
    "runbook_list": _handle_runbook_list,
    "concept_list": _handle_concept_list,
}

# ---------------------------------------------------------------------------
# JSON-RPC 2.0 MCP endpoint
# ---------------------------------------------------------------------------

def _ok(id_: Any, result: Any) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _err(id_: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


@app.post("/mcp")
async def mcp_endpoint(request: Request) -> JSONResponse:
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(_err(None, -32700, "Parse error"), status_code=400)

    method = body.get("method")
    params = body.get("params", {})
    id_ = body.get("id")

    log.info("mcp.request", method=method, id=id_)

    if method == "initialize":
        return JSONResponse(_ok(id_, {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "pod-operator-mcp", "version": "1.0.0"},
        }))

    if method == "tools/list":
        return JSONResponse(_ok(id_, {"tools": _MCP_TOOLS}))

    if method == "tools/call":
        tool_name = params.get("name")
        tool_args = params.get("arguments", {})
        handler = _HANDLERS.get(tool_name)
        if handler is None:
            return JSONResponse(_err(id_, -32602, f"Unknown tool: {tool_name}"))
        try:
            result = await handler(tool_args)
            log.info("mcp.tool_called", tool=tool_name)
            return JSONResponse(_ok(id_, {
                "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                "isError": False,
            }))
        except Exception as exc:
            log.error("mcp.tool_error", tool=tool_name, error=str(exc))
            return JSONResponse(_ok(id_, {
                "content": [{"type": "text", "text": str(exc)}],
                "isError": True,
            }))

    if method == "notifications/initialized":
        return JSONResponse(_ok(id_, {}))

    return JSONResponse(_err(id_, -32601, f"Method not found: {method}"))


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "pod-operator-mcp"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8002, log_level="info")
