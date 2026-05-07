"""
POD Operator MCP Server.

Exposes POD's read-only Operator API as an MCP (Model Context Protocol) server
that NousResearch Hermes Agent can connect to as a tool source. This lets the
Hermes Agent sidecar answer ops and approval questions without direct DB access.

All endpoints are READ-ONLY. Every mutation goes through the Approval API or
Operator API with full audit trail and explicit Daisy confirmation.

Run standalone on a non-conflicting port:
    uv run python -m pod.sidecar.mcp_server

The production-local path mounts this endpoint inside `pod.hermes.api` at /mcp.

MCP protocol: JSON-RPC 2.0 over HTTP POST /mcp
Spec: https://modelcontextprotocol.io/specification
"""

from __future__ import annotations

import json
from typing import Any

import structlog
from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pod.config import Settings
from pod.observability.health import internal_token_check, readiness
from pod.observability.logging import install_request_logging
from pod.sidecar.operator_tools import OPERATOR_MCP_TOOLS, call_operator_tool

log = structlog.get_logger()

app = FastAPI(
    title="POD Operator MCP Server",
    version="1.0.0",
    description="Read-only MCP interface for NousResearch Hermes Agent sidecar",
)
install_request_logging(app, service_name="pod-operator-mcp")

# ---------------------------------------------------------------------------
# JSON-RPC 2.0 MCP endpoint
# ---------------------------------------------------------------------------


def _ok(id_: Any, result: Any) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _err(id_: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def get_settings() -> Settings:
    return Settings()  # pyright: ignore[reportCallIssue]


def _require_internal_token(
    x_token: str | None = Header(default=None, alias="X-Token"),
    settings: Settings = Depends(get_settings),
) -> None:
    if internal_token_check(settings.internal_api_token)["status"] != "ok":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="internal token is not securely configured",
        )
    if x_token != settings.internal_api_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid internal token",
        )


@app.post("/mcp", dependencies=[Depends(_require_internal_token)])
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
        return JSONResponse(
            _ok(
                id_,
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "pod-operator-mcp", "version": "1.0.0"},
                },
            )
        )

    if method == "ping":
        return JSONResponse(_ok(id_, {}))

    if method == "tools/list":
        return JSONResponse(_ok(id_, {"tools": OPERATOR_MCP_TOOLS}))

    if method == "tools/call":
        tool_name = params.get("name")
        tool_args = params.get("arguments", {})
        try:
            result = await call_operator_tool(tool_name, tool_args)
            log.info("mcp.tool_called", tool=tool_name)
            return JSONResponse(
                _ok(
                    id_,
                    {
                        "content": [
                            {"type": "text", "text": json.dumps(result, indent=2)}
                        ],
                        "isError": False,
                    },
                )
            )
        except ValueError:
            return JSONResponse(_err(id_, -32602, f"Unknown tool: {tool_name}"))
        except Exception as exc:
            log.error("mcp.tool_error", tool=tool_name, error=str(exc))
            return JSONResponse(
                _ok(
                    id_,
                    {
                        "content": [{"type": "text", "text": str(exc)}],
                        "isError": True,
                    },
                )
            )

    if method == "notifications/initialized":
        return JSONResponse(_ok(id_, {}))

    return JSONResponse(_err(id_, -32601, f"Method not found: {method}"))


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "pod-operator-mcp"}


@app.get("/ready")
async def ready_endpoint(settings: Settings = Depends(get_settings)) -> JSONResponse:
    status_code, payload = readiness(
        {
            "internal_api_token": internal_token_check(settings.internal_api_token),
            "operator_tools": {
                "status": "ok" if OPERATOR_MCP_TOOLS else "missing",
                "count": str(len(OPERATOR_MCP_TOOLS)),
            },
        }
    )
    payload["service"] = "pod-operator-mcp"
    payload["tools"] = len(OPERATOR_MCP_TOOLS)
    return JSONResponse(payload, status_code=status_code)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8003, log_level="info")
