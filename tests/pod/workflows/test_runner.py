import pytest
from httpx import ASGITransport, AsyncClient
from unittest.mock import AsyncMock

from pod.workflows.runner import (
    app,
    close_workflow_resources,
    get_settings,
    get_workflow_graph,
)


class FakeSettings:
    database_url = "postgresql+asyncpg://pod:pod@localhost:5432/pod"
    internal_api_token = "test-token"


class FakeGraph:
    def __init__(self):
        self.inputs = []
        self.configs = []
        self.state_updates = []

    async def ainvoke(self, state, config=None) -> dict:
        self.inputs.append(state)
        self.configs.append(config)
        if not isinstance(state, dict):
            return {"concept_id": "concept-1", "current_state": "published"}
        return {
            **state,
            "current_state": "approval_requested",
            "approval_id": "approval:concept-1",
        }

    async def aupdate_state(self, config, values, as_node=None):
        self.state_updates.append(
            {"config": config, "values": values, "as_node": as_node}
        )
        return config


class FakeCheckpointer:
    def __init__(self):
        self.setup_calls = 0

    async def setup(self):
        self.setup_calls += 1


class FakeCheckpointerContext:
    def __init__(self):
        self.checkpointer = FakeCheckpointer()
        self.enter_calls = 0
        self.exit_calls = 0

    async def __aenter__(self):
        self.enter_calls += 1
        return self.checkpointer

    async def __aexit__(self, exc_type, exc, traceback):
        self.exit_calls += 1


@pytest.fixture
def fake_graph():
    graph = FakeGraph()
    app.dependency_overrides[get_settings] = lambda: FakeSettings()
    app.dependency_overrides[get_workflow_graph] = lambda: graph
    yield graph
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_workflow_graph_dependency_reuses_checkpointer_until_shutdown(mocker):
    await close_workflow_resources()
    context = FakeCheckpointerContext()
    from_conn = mocker.patch(
        "pod.workflows.runner.AsyncPostgresSaver.from_conn_string",
        return_value=context,
    )
    graph = FakeGraph()
    build_graph = mocker.patch("pod.workflows.runner.build_graph", return_value=graph)

    first = get_workflow_graph(FakeSettings())
    assert await first.__anext__() is graph
    await first.aclose()
    second = get_workflow_graph(FakeSettings())
    assert await second.__anext__() is graph
    await second.aclose()

    assert from_conn.call_count == 1
    assert context.enter_calls == 1
    assert context.checkpointer.setup_calls == 1
    build_graph.assert_called_once_with(checkpointer=context.checkpointer)

    await close_workflow_resources()
    assert context.exit_calls == 1


@pytest.mark.asyncio
async def test_start_listing_workflow_invokes_graph(fake_graph):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/workflows/listing/start",
            headers={"X-Token": "test-token"},
            json={
                "concept_id": "concept-1",
                "store_id": "store-1",
                "correlation_id": "corr-1",
                "concept_data": {"seed": "billable hours joke"},
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["workflow"] == "listing"
    assert body["concept_id"] == "concept-1"
    assert body["current_state"] == "approval_requested"
    assert body["approval_id"] == "approval:concept-1"
    assert len(body["thread_id"]) == 36
    assert fake_graph.inputs == [
        {
            "concept_id": "concept-1",
            "store_id": "store-1",
            "correlation_id": "corr-1",
            "thread_id": body["thread_id"],
            "current_state": "concept_ingested",
            "concept_data": {"seed": "billable hours joke"},
        }
    ]
    assert fake_graph.configs == [{"configurable": {"thread_id": body["thread_id"]}}]


@pytest.mark.asyncio
async def test_start_listing_workflow_uses_stable_thread_for_idempotency_key(
    fake_graph,
):
    payload = {
        "concept_id": "concept-1",
        "store_id": "store-1",
        "correlation_id": "corr-1",
        "idempotency_key": "msg-1",
        "concept_data": {"seed": "billable hours joke"},
    }
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        first = await client.post(
            "/workflows/listing/start",
            headers={"X-Token": "test-token"},
            json=payload,
        )
        second = await client.post(
            "/workflows/listing/start",
            headers={"X-Token": "test-token"},
            json=payload,
        )

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["thread_id"] == second.json()["thread_id"]
    assert fake_graph.configs == [
        {"configurable": {"thread_id": first.json()["thread_id"]}},
        {"configurable": {"thread_id": first.json()["thread_id"]}},
    ]


@pytest.mark.asyncio
async def test_unknown_workflow_returns_404(fake_graph):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/workflows/not-real/start",
            headers={"X-Token": "test-token"},
            json={"concept_id": "concept-1", "store_id": "store-1"},
        )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_start_listing_workflow_requires_internal_token(fake_graph):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/workflows/listing/start",
            json={"concept_id": "concept-1", "store_id": "store-1"},
        )

    assert response.status_code == 401
    assert fake_graph.inputs == []


@pytest.mark.asyncio
async def test_health_returns_ok(fake_graph):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_ready_reports_compiled_graph(mocker, fake_graph):
    mocker.patch(
        "pod.workflows.runner.check_database",
        new=AsyncMock(return_value={"status": "ok"}),
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ready")

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["checks"]["workflow_graph"]["status"] == "ok"
    assert response.json()["checks"]["database"] == {"status": "ok"}


@pytest.mark.asyncio
async def test_ready_reports_not_ready_when_database_is_down(mocker, fake_graph):
    mocker.patch(
        "pod.workflows.runner.check_database",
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
async def test_resume_workflow_approve_continues_to_publish(fake_graph):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/workflows/listing/resume",
            headers={"X-Token": "test-token"},
            json={"thread_id": "test-thread-id", "decision": "approve"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["thread_id"] == "test-thread-id"
    assert body["current_state"] == "published"
    assert fake_graph.configs[-1] == {"configurable": {"thread_id": "test-thread-id"}}


@pytest.mark.asyncio
async def test_resume_workflow_reject_updates_checkpoint_without_publishing(
    mocker, fake_graph
):
    persist_terminal = mocker.patch(
        "pod.workflows.runner._persist_terminal_listing_state"
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/workflows/listing/resume",
            headers={"X-Token": "test-token"},
            json={
                "thread_id": "test-thread-id",
                "decision": "reject",
                "concept_id": "concept-1",
                "listing_id": "corr-1",
            },
        )

    assert response.status_code == 200
    assert response.json()["current_state"] == "rejected"
    assert fake_graph.inputs == []
    assert fake_graph.state_updates == [
        {
            "config": {"configurable": {"thread_id": "test-thread-id"}},
            "values": {"current_state": "rejected"},
            "as_node": "approval",
        }
    ]
    persist_terminal.assert_awaited_once()
    assert persist_terminal.call_args.kwargs == {
        "concept_id": "concept-1",
        "listing_id": "corr-1",
        "current_state": "rejected",
    }
