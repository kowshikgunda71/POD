import pytest
from httpx import ASGITransport, AsyncClient
from unittest.mock import AsyncMock

from pod.contracts.hermes import HermesOutput
from pod.hermes.api import app, get_settings
from pod.sidecar.operator_tools import OPERATOR_MCP_TOOLS


class FakeSettings:
    internal_api_token = "test-token"
    openai_api_key = "openai-token"
    anthropic_api_key = "anthropic-token"
    database_url = "postgresql+asyncpg://pod:pod@localhost:5432/pod"


def _output() -> HermesOutput:
    return HermesOutput(
        result={"ok": True},
        confidence_score=0.9,
        tool_calls_succeeded=[],
        tool_calls_failed=[],
        reasoning_summary="ok",
        escalation_recommended=False,
        model_used="test-model",
        latency_ms=12,
        cost_usd=0.001,
    )


@pytest.fixture(autouse=True)
def settings_override():
    app.dependency_overrides[get_settings] = lambda: FakeSettings()
    yield
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_hermes_invoke_requires_internal_token(mocker):
    invoke = mocker.patch("pod.hermes.api.invoke", return_value=_output())

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/hermes/invoke",
            json={
                "role": "queue_triage",
                "task_prompt": "check queues",
                "store_id": "store-1",
                "correlation_id": "corr-1",
            },
        )

    assert response.status_code == 401
    invoke.assert_not_called()


@pytest.mark.asyncio
async def test_hermes_invoke_calls_requested_role(mocker):
    invoke = mocker.patch("pod.hermes.api.invoke", return_value=_output())

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/hermes/invoke",
            headers={"X-Token": "test-token"},
            json={
                "role": "queue_triage",
                "task_prompt": "check queues",
                "store_id": "store-1",
                "correlation_id": "corr-1",
            },
        )

    hermes_input = invoke.call_args.args[0]
    assert hermes_input.role == "queue_triage"
    assert hermes_input.task_prompt == "check queues"
    assert response.status_code == 200
    assert response.json()["result"] == {"ok": True}


@pytest.mark.asyncio
async def test_hermes_health_returns_ok():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_hermes_ready_reports_model_provider_configuration(mocker):
    mocker.patch(
        "pod.hermes.api.check_database",
        new=AsyncMock(return_value={"status": "ok"}),
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {
            "database": {"status": "ok"},
            "openai_api_key": {"status": "ok"},
            "anthropic_api_key": {"status": "ok"},
            "internal_api_token": {"status": "ok"},
        },
    }


@pytest.mark.asyncio
async def test_hermes_ready_reports_not_ready_when_database_is_down(mocker):
    mocker.patch(
        "pod.hermes.api.check_database",
        new=AsyncMock(return_value={"status": "error", "message": "db down"}),
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ready")

    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"
    assert response.json()["checks"]["database"]["status"] == "error"


@pytest.mark.asyncio
async def test_hermes_api_mounts_read_only_mcp_endpoint():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/mcp",
            headers={"X-Token": "test-token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )

    assert response.status_code == 200
    expected_names = {tool["name"] for tool in OPERATOR_MCP_TOOLS}
    actual_names = {tool["name"] for tool in response.json()["result"]["tools"]}
    assert actual_names == expected_names


@pytest.mark.asyncio
async def test_hermes_mcp_endpoint_requires_internal_token():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )

    assert response.status_code == 401
