import pytest
from httpx import ASGITransport, AsyncClient

from pod.workflows.runner import app, get_workflow_graph


class FakeGraph:
    def __init__(self):
        self.inputs = []

    async def ainvoke(self, state: dict) -> dict:
        self.inputs.append(state)
        return {
            **state,
            "current_state": "approval_requested",
            "approval_id": "approval:concept-1",
        }


@pytest.fixture
def fake_graph():
    graph = FakeGraph()
    app.dependency_overrides[get_workflow_graph] = lambda: graph
    yield graph
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_start_listing_workflow_invokes_graph(fake_graph):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/workflows/listing/start",
            json={
                "concept_id": "concept-1",
                "store_id": "store-1",
                "correlation_id": "corr-1",
                "concept_data": {"seed": "billable hours joke"},
            },
        )

    assert response.status_code == 200
    assert fake_graph.inputs == [
        {
            "concept_id": "concept-1",
            "store_id": "store-1",
            "correlation_id": "corr-1",
            "current_state": "concept_ingested",
            "concept_data": {"seed": "billable hours joke"},
        }
    ]
    assert response.json() == {
        "workflow": "listing",
        "concept_id": "concept-1",
        "current_state": "approval_requested",
        "approval_id": "approval:concept-1",
    }


@pytest.mark.asyncio
async def test_unknown_workflow_returns_404(fake_graph):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/workflows/not-real/start",
            json={"concept_id": "concept-1", "store_id": "store-1"},
        )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_health_returns_ok(fake_graph):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_ready_reports_compiled_graph(fake_graph):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ready")

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["checks"]["workflow_graph"]["status"] == "ok"
