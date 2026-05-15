"""Tests for operator cockpit endpoints."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from pod.approval.api import app
from pod.operator.cockpit import _get_db_session  # pyright: ignore[reportMissingImports]

TOKEN = "test-secure-token-for-cockpit"
HEADERS = {"X-Token": TOKEN}
STORE_ID = "store-1"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://pod:pod@localhost/pod")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("INTERNAL_API_TOKEN", TOKEN)
    monkeypatch.setenv("STORE_ID", STORE_ID)
    return TestClient(app)


@pytest.fixture
def mock_db_session():
    session = AsyncMock()
    result = MagicMock()
    result.mappings.return_value.all.return_value = []
    result.mappings.return_value.first.return_value = None
    session.execute.return_value = result
    return session


class TestCockpitApprovalsRoute:
    def test_route_exists_in_app(self):
        routes = [r.path for r in app.routes]  # type: ignore[attr-defined]
        assert "/cockpit/approvals" in routes

    def test_requires_auth(self, client):
        resp = client.get("/cockpit/approvals", params={"store_id": STORE_ID})
        assert resp.status_code == 401

    def test_returns_inbox_structure(self, client, mock_db_session):
        async def _override():
            yield mock_db_session

        app.dependency_overrides[_get_db_session] = _override
        try:
            with patch("pod.approval.api._require_internal_token"):
                resp = client.get(
                    "/cockpit/approvals",
                    params={"store_id": STORE_ID},
                    headers=HEADERS,
                )
        finally:
            app.dependency_overrides.pop(_get_db_session, None)
        assert resp.status_code == 200
        data = resp.json()
        assert "inbox" in data
        assert "total" in data
        assert "store_id" in data


class TestCockpitRecoveryRoute:
    def test_route_exists_in_app(self):
        routes = [r.path for r in app.routes]  # type: ignore[attr-defined]
        assert "/cockpit/recovery" in routes

    def test_returns_recovery_structure(self, client, mock_db_session):
        async def _override():
            yield mock_db_session

        app.dependency_overrides[_get_db_session] = _override
        try:
            with patch("pod.approval.api._require_internal_token"):
                resp = client.get(
                    "/cockpit/recovery",
                    params={"store_id": STORE_ID},
                    headers=HEADERS,
                )
        finally:
            app.dependency_overrides.pop(_get_db_session, None)
        assert resp.status_code == 200
        data = resp.json()
        assert "recovery_listings" in data


class TestCockpitResumeFailuresRoute:
    def test_route_exists_in_app(self):
        routes = [r.path for r in app.routes]  # type: ignore[attr-defined]
        assert "/cockpit/resume-failures" in routes

    def test_returns_failures_structure(self, client, mock_db_session):
        async def _override():
            yield mock_db_session

        app.dependency_overrides[_get_db_session] = _override
        try:
            with patch("pod.approval.api._require_internal_token"):
                resp = client.get("/cockpit/resume-failures", headers=HEADERS)
        finally:
            app.dependency_overrides.pop(_get_db_session, None)
        assert resp.status_code == 200
        data = resp.json()
        assert "resume_failures" in data


class TestCockpitEvidenceRoute:
    def test_route_exists_in_app(self):
        routes = [r.path for r in app.routes]  # type: ignore[attr-defined]
        assert "/cockpit/evidence" in routes

    def test_returns_evidence_structure(self, client, mock_db_session):
        async def _override():
            yield mock_db_session

        app.dependency_overrides[_get_db_session] = _override
        try:
            with patch("pod.approval.api._require_internal_token"):
                resp = client.get(
                    "/cockpit/evidence",
                    params={"store_id": STORE_ID},
                    headers=HEADERS,
                )
        finally:
            app.dependency_overrides.pop(_get_db_session, None)
        assert resp.status_code == 200
        data = resp.json()
        assert "evidence_bundles" in data


class TestCockpitEditDraftsRoute:
    def test_route_exists_in_app(self):
        routes = [r.path for r in app.routes]  # type: ignore[attr-defined]
        assert "/cockpit/edit-drafts" in routes


class TestCockpitConceptsRoute:
    def test_route_exists_in_app(self):
        routes = [r.path for r in app.routes]  # type: ignore[attr-defined]
        assert "/cockpit/concepts" in routes


class TestCockpitLaunchChecklistRoute:
    def test_route_exists_in_app(self):
        routes = [r.path for r in app.routes]  # type: ignore[attr-defined]
        assert "/cockpit/launch-checklist" in routes

    def test_returns_checklist_structure(self, client, monkeypatch):
        import httpx

        monkeypatch.setenv("INTERNAL_API_TOKEN", TOKEN)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "real-key")

        async def _fake_get(self, url, **_kw):
            return MagicMock(status_code=200)

        with (
            patch("pod.approval.api._require_internal_token"),
            patch.object(httpx.AsyncClient, "get", _fake_get),
        ):
            resp = client.get("/cockpit/launch-checklist", headers=HEADERS)
        assert resp.status_code == 200
        data = resp.json()
        assert "checklist" in data
        assert "launch_ready" in data
        assert "failed_checks" in data
        assert isinstance(data["checklist"], list)


class TestSnoozeEndpoint:
    def test_snooze_endpoint_exists_in_app(self):
        routes = [r.path for r in app.routes]  # type: ignore[attr-defined]
        assert "/operator/approvals/{concept_id}/snooze" in routes

    def test_snooze_requires_auth(self, client):
        resp = client.post(
            "/operator/approvals/c1/snooze",
            json={"snoozed_by": "daisy", "reason": "reviewing later"},
        )
        assert resp.status_code == 401
