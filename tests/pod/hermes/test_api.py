import pytest
from httpx import ASGITransport, AsyncClient

from pod.contracts.hermes import HermesOutput
from pod.hermes.api import app, get_settings


class FakeSettings:
    internal_api_token = "test-token"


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
