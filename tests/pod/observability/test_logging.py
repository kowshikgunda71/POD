import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from pod.observability.logging import REQUEST_ID_HEADER, install_request_logging


def _app() -> FastAPI:
    app = FastAPI()
    install_request_logging(app, service_name="test-service")

    @app.get("/ok")
    async def ok() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("boom")

    return app


@pytest.mark.asyncio
async def test_request_logging_preserves_request_id(capsys):
    async with AsyncClient(
        transport=ASGITransport(app=_app()), base_url="http://test"
    ) as client:
        response = await client.get("/ok", headers={REQUEST_ID_HEADER: "req-test-1"})

    assert response.status_code == 200
    assert response.headers[REQUEST_ID_HEADER] == "req-test-1"

    logs = capsys.readouterr().out
    assert "http.request.completed" in logs
    assert "req-test-1" in logs
    assert "test-service" in logs
    assert "duration_ms" in logs


@pytest.mark.asyncio
async def test_request_logging_records_unhandled_exceptions(capsys):
    async with AsyncClient(
        transport=ASGITransport(app=_app(), raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.get("/boom", headers={REQUEST_ID_HEADER: "req-boom-1"})

    assert response.status_code == 500

    logs = capsys.readouterr().out
    assert "http.request.failed" in logs
    assert "req-boom-1" in logs
    assert "RuntimeError" in logs
    assert "boom" in logs
