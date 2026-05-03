import json

import pytest
from httpx import ASGITransport, AsyncClient

from pod.hermes.executor import execute_tool
from pod.sidecar.mcp_server import app
from pod.sidecar.operator_tools import (
    OPERATOR_MCP_TOOLS,
    call_operator_tool,
    register_operator_tool_impls,
)


@pytest.mark.asyncio
async def test_operator_tools_power_hermes_executor_after_registration():
    register_operator_tool_impls()

    result = await execute_tool("system_health", {"include_latency": True})

    assert result["ok"] is True
    assert result["stub"] is False
    assert result["result"]["status"] == "healthy"
    assert result["result"]["services"]["hermes"] == "up"


@pytest.mark.asyncio
async def test_mcp_server_lists_shared_operator_tool_catalog():
    expected_names = {tool["name"] for tool in OPERATOR_MCP_TOOLS}

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        )

    assert response.status_code == 200
    tool_names = {tool["name"] for tool in response.json()["result"]["tools"]}
    assert tool_names == expected_names


@pytest.mark.asyncio
async def test_mcp_server_calls_shared_operator_tool_handler():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "approval_lookup",
                    "arguments": {"concept_id": "concept-1"},
                },
            },
        )

    assert response.status_code == 200
    payload = response.json()["result"]
    tool_result = json.loads(payload["content"][0]["text"])
    assert payload["isError"] is False
    assert tool_result == await call_operator_tool(
        "approval_lookup", {"concept_id": "concept-1"}
    )
    assert tool_result["concept_id"] == "concept-1"


@pytest.mark.asyncio
async def test_mcp_server_supports_ping():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 3, "method": "ping"}
        )

    assert response.status_code == 200
    assert response.json()["result"] == {}


@pytest.mark.asyncio
async def test_mcp_server_ready_reports_tool_count():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "service": "pod-operator-mcp",
        "tools": len(OPERATOR_MCP_TOOLS),
    }


@pytest.mark.asyncio
async def test_security_tools_are_available_through_shared_operator_catalog():
    tool_names = {tool["name"] for tool in OPERATOR_MCP_TOOLS}

    assert "security_self_check" in tool_names
    assert "self_healing_plan" in tool_names

    check = await call_operator_tool("security_self_check", {"scope": "standard"})
    plan = await call_operator_tool(
        "self_healing_plan", {"scope": "standard", "include_commands": False}
    )

    assert check["status"] in {"healthy", "warning", "critical"}
    assert "findings" in check
    assert "safe_auto_actions" in plan
    assert "manual_confirmation_required" in plan
