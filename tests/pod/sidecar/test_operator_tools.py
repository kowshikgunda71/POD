import json

import httpx
import pytest
import respx
from httpx import ASGITransport, AsyncClient

from pod.hermes.executor import execute_tool
from pod.sidecar.mcp_server import app, get_settings
from pod.sidecar.operator_tools import (
    OPERATOR_MCP_TOOLS,
    call_operator_tool,
    register_operator_tool_impls,
)


class FakeSettings:
    internal_api_token = "test-token"


class FakeOperatorSettings:
    internal_api_token = "test-token"
    approval_api_url = "http://approval.test"
    workflow_runner_api_url = "http://runner.test"
    hermes_api_url = "http://hermes.test"
    sqs_queue_url = ""
    aws_region = "us-east-1"
    aws_access_key_id = "test"
    aws_secret_access_key = "test"


@pytest.fixture(autouse=True)
def settings_override():
    app.dependency_overrides[get_settings] = lambda: FakeSettings()
    yield
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_operator_tools_power_hermes_executor_after_registration(mocker):
    register_operator_tool_impls()
    mocker.patch(
        "pod.sidecar.operator_tools._load_settings",
        return_value=FakeOperatorSettings(),
    )

    async def ready_probe(_client, *, service, base_url, headers, include_latency):
        return {
            "service": service,
            "url": f"{base_url}/ready",
            "status": "up",
            "http_status": 200,
            "payload": {"status": "ready"},
        }

    mocker.patch("pod.sidecar.operator_tools._ready_probe", new=ready_probe)

    result = await execute_tool("system_health", {"include_latency": True})

    assert result["ok"] is True
    assert result["stub"] is False
    assert result["result"]["status"] == "healthy"
    assert result["result"]["services"]["hermes_api"] == "up"
    assert result["result"]["source"] == "live_readiness_endpoints"


@pytest.mark.asyncio
async def test_queue_stats_reports_unavailable_when_sqs_is_not_configured(mocker):
    mocker.patch(
        "pod.sidecar.operator_tools._load_settings",
        return_value=FakeOperatorSettings(),
    )

    result = await call_operator_tool("queue_stats", {"queue_name": "concept_ingest"})

    assert result["status"] == "unavailable"
    assert result["queue"] == "concept_ingest"
    assert result["reason"] == "sqs_queue_url is not configured"


@pytest.mark.asyncio
async def test_mcp_server_lists_shared_operator_tool_catalog():
    expected_names = {tool["name"] for tool in OPERATOR_MCP_TOOLS}

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/mcp",
            headers={"X-Token": "test-token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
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
            headers={"X-Token": "test-token"},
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
            "/mcp",
            headers={"X-Token": "test-token"},
            json={"jsonrpc": "2.0", "id": 3, "method": "ping"},
        )

    assert response.status_code == 200
    assert response.json()["result"] == {}


@pytest.mark.asyncio
async def test_mcp_server_requires_internal_token():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 4, "method": "tools/list"}
        )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_mcp_server_ready_reports_tool_count():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ready")

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["service"] == "pod-operator-mcp"
    assert response.json()["tools"] == len(OPERATOR_MCP_TOOLS)
    assert response.json()["checks"]["internal_api_token"] == {"status": "ok"}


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


@pytest.mark.asyncio
async def test_owner_edit_tools_in_mcp_catalog():
    tool_names = {tool["name"] for tool in OPERATOR_MCP_TOOLS}
    assert "create_owner_edit_draft" in tool_names
    assert "submit_owner_edit_draft" in tool_names


@pytest.mark.asyncio
async def test_create_owner_edit_draft_calls_approval_api(mocker):
    mocker.patch(
        "pod.sidecar.operator_tools._load_settings",
        return_value=FakeOperatorSettings(),
    )
    draft_response = {
        "draft_id": "owner-edit:concept-1:abc",
        "concept_id": "concept-1",
        "status": "draft",
        "diff": {"title": ["old title", "new title"]},
        "review_packet": {},
    }

    with respx.mock:
        respx.post("http://approval.test/operator/approvals/concept-1/edit-draft").mock(
            return_value=httpx.Response(200, json=draft_response)
        )
        result = await call_operator_tool(
            "create_owner_edit_draft",
            {
                "concept_id": "concept-1",
                "edit_intent": "fix the title",
                "manual_patch": {"title": "new title"},
                "agent_assist": False,
                "requested_by": "operator",
            },
        )

    assert result["draft_id"] == "owner-edit:concept-1:abc"
    assert result["status"] == "draft"
    assert result["requires_human_confirmation"] is True


@pytest.mark.asyncio
async def test_create_owner_edit_draft_returns_not_found_on_404(mocker):
    mocker.patch(
        "pod.sidecar.operator_tools._load_settings",
        return_value=FakeOperatorSettings(),
    )

    with respx.mock:
        respx.post("http://approval.test/operator/approvals/missing/edit-draft").mock(
            return_value=httpx.Response(404)
        )
        result = await call_operator_tool(
            "create_owner_edit_draft",
            {
                "concept_id": "missing",
                "edit_intent": "fix",
                "requested_by": "operator",
            },
        )

    assert result["status"] == "not_found"
    assert result["concept_id"] == "missing"


@pytest.mark.asyncio
async def test_create_owner_edit_draft_returns_conflict_on_409(mocker):
    mocker.patch(
        "pod.sidecar.operator_tools._load_settings",
        return_value=FakeOperatorSettings(),
    )

    with respx.mock:
        respx.post("http://approval.test/operator/approvals/concept-1/edit-draft").mock(
            return_value=httpx.Response(
                409, json={"detail": "approval already decided"}
            )
        )
        result = await call_operator_tool(
            "create_owner_edit_draft",
            {
                "concept_id": "concept-1",
                "edit_intent": "fix",
                "requested_by": "operator",
            },
        )

    assert result["status"] == "conflict"
    assert result["detail"] == "approval already decided"


@pytest.mark.asyncio
async def test_create_owner_edit_draft_returns_unavailable_when_api_down(mocker):
    mocker.patch(
        "pod.sidecar.operator_tools._load_settings",
        return_value=FakeOperatorSettings(),
    )

    with respx.mock:
        respx.post("http://approval.test/operator/approvals/concept-1/edit-draft").mock(
            side_effect=httpx.ConnectError("connection refused")
        )
        result = await call_operator_tool(
            "create_owner_edit_draft",
            {
                "concept_id": "concept-1",
                "edit_intent": "fix",
                "requested_by": "operator",
            },
        )

    assert result["status"] == "unavailable"
    assert result["requires_human_confirmation"] is True


@pytest.mark.asyncio
async def test_submit_owner_edit_draft_calls_approval_api(mocker):
    mocker.patch(
        "pod.sidecar.operator_tools._load_settings",
        return_value=FakeOperatorSettings(),
    )
    submit_response = {
        "concept_id": "concept-1",
        "draft_id": "owner-edit:concept-1:abc",
        "status": "submitted",
        "new_approval_id": "approval:concept-1:v2",
    }

    with respx.mock:
        respx.post(
            "http://approval.test/operator/approvals/concept-1/edit-draft/owner-edit:concept-1:abc/submit"
        ).mock(return_value=httpx.Response(200, json=submit_response))
        result = await call_operator_tool(
            "submit_owner_edit_draft",
            {
                "concept_id": "concept-1",
                "draft_id": "owner-edit:concept-1:abc",
                "submitted_by": "operator",
            },
        )

    assert result["status"] == "submitted"
    assert result["new_approval_id"] == "approval:concept-1:v2"


@pytest.mark.asyncio
async def test_submit_owner_edit_draft_returns_not_found_on_404(mocker):
    mocker.patch(
        "pod.sidecar.operator_tools._load_settings",
        return_value=FakeOperatorSettings(),
    )

    with respx.mock:
        respx.post(
            "http://approval.test/operator/approvals/concept-1/edit-draft/bad-draft/submit"
        ).mock(return_value=httpx.Response(404))
        result = await call_operator_tool(
            "submit_owner_edit_draft",
            {
                "concept_id": "concept-1",
                "draft_id": "bad-draft",
                "submitted_by": "operator",
            },
        )

    assert result["status"] == "not_found"
    assert result["draft_id"] == "bad-draft"
