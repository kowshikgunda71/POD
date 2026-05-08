import pytest
import httpx
import respx
from httpx import ASGITransport, AsyncClient
from unittest.mock import AsyncMock

from sqlalchemy.dialects import postgresql

from pod.approval.api import (
    _approval_request_statement,
    app,
    close_db_engine,
    get_db_session,
    get_settings,
    get_telegram_client,
)


class FakeSettings:
    internal_api_token = "test-token"
    telegram_bot_token = "telegram-token"
    database_url = "postgresql+asyncpg://pod:pod@localhost:5432/pod"
    approval_api_url = "http://localhost:8000"
    workflow_runner_api_url = "http://localhost:8001"
    runtime_mode = "local"
    store_marketplace = "etsy"
    etsy_listing_state = "draft"


class FakeTelegramClient:
    def __init__(self):
        self.prompts: list[dict] = []

    async def send_approval_prompt(
        self,
        chat_id: int,
        concept_id: str,
        design_preview_url: str,
        review_packet: dict | None = None,
    ) -> dict:
        self.prompts.append(
            {
                "chat_id": chat_id,
                "concept_id": concept_id,
                "design_preview_url": design_preview_url,
                "review_packet": review_packet,
            }
        )
        return {"ok": True, "result": {"message_id": 42}}


class FakeEngine:
    def __init__(self):
        self.dispose_calls = 0

    async def dispose(self):
        self.dispose_calls += 1


class FakeSessionContext:
    async def __aenter__(self):
        return "session"

    async def __aexit__(self, exc_type, exc, traceback):
        return None


class FakeSessionFactory:
    def __call__(self):
        return FakeSessionContext()


class FakeDbSession:
    def __init__(self):
        self.statements = []
        self.commits = 0
        self.rollbacks = 0
        self.execute_result = None
        self.execute_results = []
        self.commit_error = None

    async def execute(self, statement):
        self.statements.append(statement)
        if self.execute_results:
            return self.execute_results.pop(0)
        return self.execute_result

    async def commit(self):
        if self.commit_error:
            raise self.commit_error
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1

    def params_for(self, index: int) -> dict:
        return self.statements[index].compile().params

    def sql_for(self, index: int) -> str:
        return str(self.statements[index].compile())


class FakeExecuteResult:
    def __init__(self, rowcount: int):
        self.rowcount = rowcount


class FakeMappings:
    def __init__(self, rows: list[dict]):
        self.rows = rows

    def first(self):
        return self.rows[0] if self.rows else None

    def all(self):
        return self.rows


class FakeMappingsResult:
    def __init__(self, rows: list[dict]):
        self.rows = rows

    def mappings(self):
        return FakeMappings(self.rows)


@pytest.mark.asyncio
async def test_db_session_dependency_reuses_engine_until_shutdown(mocker):
    await close_db_engine()
    engine = FakeEngine()
    make_engine = mocker.patch("pod.approval.api.make_engine", return_value=engine)
    make_session_factory = mocker.patch(
        "pod.approval.api.make_session_factory",
        return_value=FakeSessionFactory(),
    )

    first = get_db_session(FakeSettings())
    assert await first.__anext__() == "session"
    await first.aclose()
    second = get_db_session(FakeSettings())
    assert await second.__anext__() == "session"
    await second.aclose()

    make_engine.assert_called_once_with(FakeSettings.database_url)
    make_session_factory.assert_called_once_with(engine)
    assert engine.dispose_calls == 0

    await close_db_engine()
    assert engine.dispose_calls == 1


@pytest.fixture
def fake_telegram():
    client = FakeTelegramClient()
    app.dependency_overrides[get_settings] = lambda: FakeSettings()
    app.dependency_overrides[get_telegram_client] = lambda: client
    app.dependency_overrides[get_db_session] = lambda: None
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
def fake_db():
    session = FakeDbSession()
    app.dependency_overrides[get_settings] = lambda: FakeSettings()
    app.dependency_overrides[get_telegram_client] = lambda: FakeTelegramClient()
    app.dependency_overrides[get_db_session] = lambda: session
    yield session
    app.dependency_overrides.clear()


def test_approval_request_statement_is_idempotent_for_retries():
    statement = _approval_request_statement(
        approval_id="approval:concept-1",
        concept_id="concept-1",
        design_version_id="design-v1",
        thread_id="thread-1",
    )

    sql = str(statement.compile(dialect=postgresql.dialect()))

    assert "ON CONFLICT (approval_id) DO UPDATE" in sql
    assert "design_version_id" in sql
    assert "thread_id" in sql


@pytest.mark.asyncio
async def test_send_approval_requires_internal_token(fake_telegram):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/send",
            json={
                "chat_id": 12345,
                "concept_id": "concept-1",
                "design_preview_url": "https://r2.example/preview.png",
            },
        )

    assert response.status_code == 401
    assert fake_telegram.prompts == []


@pytest.mark.asyncio
async def test_send_approval_triggers_telegram_prompt(fake_telegram):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/send",
            headers={"X-Token": "test-token"},
            json={
                "chat_id": 12345,
                "concept_id": "concept-1",
                "design_preview_url": "https://r2.example/preview.png",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "approval_id": "approval:concept-1",
        "concept_id": "concept-1",
        "status": "approval_requested",
        "telegram_message_id": 42,
        "review_packet": body["review_packet"],
    }
    assert body["review_packet"]["preview_url"] == "https://r2.example/preview.png"
    assert body["review_packet"]["marketplace_target"] == "etsy"
    assert body["review_packet"]["price_display"] == "$19.99"
    assert body["review_packet"]["runtime_mode"] == "local"
    assert body["review_packet"]["publish_effect"] == "mock_published"
    assert body["review_packet"]["external_mutation"] is False
    assert body["review_packet"]["recommended_action"] == "needs_edits"
    assert fake_telegram.prompts == [
        {
            "chat_id": 12345,
            "concept_id": "concept-1",
            "design_preview_url": "https://r2.example/preview.png",
            "review_packet": body["review_packet"],
        }
    ]


@pytest.mark.asyncio
async def test_send_approval_persists_approval_request(fake_db):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/send",
            headers={"X-Token": "test-token"},
            json={
                "chat_id": 12345,
                "concept_id": "concept-1",
                "design_preview_url": "https://r2.example/preview.png",
                "design_version_id": "design-v1",
                "thread_id": "thread-1",
            },
        )

    assert response.status_code == 200
    assert "INSERT INTO approvals" in fake_db.sql_for(0)
    assert fake_db.params_for(0)["approval_id"] == "approval:concept-1"
    assert fake_db.params_for(0)["concept_id"] == "concept-1"
    assert fake_db.params_for(0)["design_version_id"] == "design-v1"
    assert fake_db.params_for(0)["thread_id"] == "thread-1"
    assert fake_db.params_for(0)["decision"] is None
    assert fake_db.commits == 1


@pytest.mark.asyncio
async def test_send_approval_rolls_back_and_skips_telegram_when_persistence_fails():
    session = FakeDbSession()
    session.commit_error = RuntimeError("database commit failed")
    telegram = FakeTelegramClient()
    app.dependency_overrides[get_settings] = lambda: FakeSettings()
    app.dependency_overrides[get_telegram_client] = lambda: telegram
    app.dependency_overrides[get_db_session] = lambda: session

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/approvals/send",
                headers={"X-Token": "test-token"},
                json={
                    "chat_id": 12345,
                    "concept_id": "concept-1",
                    "design_preview_url": "https://r2.example/preview.png",
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 500
    assert session.rollbacks == 1
    assert telegram.prompts == []


@pytest.mark.asyncio
async def test_callback_records_decision_from_button_data(fake_telegram):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/callback",
            headers={"X-Token": "test-token"},
            json={
                "callback_query_id": "cb-1",
                "data": "approve:concept-1",
                "decided_by": "daisy",
            },
        )

    assert response.status_code == 200
    assert response.json() == {
        "approval_id": "approval:concept-1",
        "concept_id": "concept-1",
        "decision": "approve",
        "current_state": "approved",
        "decided_by": "daisy",
    }


@pytest.mark.asyncio
async def test_callback_persists_decision(fake_db):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/callback",
            headers={"X-Token": "test-token"},
            json={
                "callback_query_id": "cb-1",
                "data": "reject:concept-1",
                "decided_by": "daisy",
            },
        )

    assert response.status_code == 200
    assert "UPDATE approvals" in fake_db.sql_for(1)
    assert fake_db.params_for(1)["approval_id_1"] == "approval:concept-1"
    assert fake_db.params_for(1)["decision"] == "reject"
    assert fake_db.params_for(1)["decided_by"] == "daisy"
    assert fake_db.params_for(1)["decided_at"] is not None
    assert fake_db.commits == 1


@pytest.mark.asyncio
async def test_callback_resumes_workflow_after_decision(mocker, fake_db):
    mocker.patch(
        "pod.approval.api._get_approval_context_for_concept",
        new=AsyncMock(return_value={"thread_id": "thread-123", "decision": None}),
    )

    with respx.mock:
        resume_route = respx.post(
            "http://localhost:8001/workflows/listing/resume"
        ).mock(return_value=httpx.Response(200, json={"current_state": "published"}))

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/approvals/callback",
                headers={"X-Token": "test-token"},
                json={
                    "callback_query_id": "cb-1",
                    "data": "approve:concept-1",
                    "decided_by": "daisy",
                },
            )

    assert response.status_code == 200
    assert resume_route.called
    assert resume_route.calls[0].request.headers["X-Token"] == "test-token"
    assert resume_route.calls[0].request.content == (
        b'{"thread_id":"thread-123","decision":"approve",'
        b'"concept_id":"concept-1","listing_id":null}'
    )
    assert "INSERT INTO workflow_resume_outbox" in fake_db.sql_for(1)
    assert fake_db.params_for(1)["outbox_id"] == "workflow-resume:approval:concept-1"
    assert fake_db.params_for(1)["status"] == "pending"


@pytest.mark.asyncio
async def test_callback_needs_edits_marks_listing_without_deciding(fake_db):
    fake_db.execute_results = [
        FakeMappingsResult(
            [
                {
                    "approval_id": "approval:concept-1",
                    "concept_id": "concept-1",
                    "listing_id": "listing-1",
                    "design_version_id": "design-v1",
                    "thread_id": "thread-1",
                    "decision": None,
                }
            ]
        ),
        FakeMappingsResult(
            [
                {
                    "listing_id": "listing-1",
                    "concept_id": "concept-1",
                    "state": "approval_requested",
                    "metadata": {"seo_data": {"title": "Old Title"}},
                }
            ]
        ),
        FakeExecuteResult(rowcount=1),
    ]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/callback",
            headers={"X-Token": "test-token"},
            json={
                "callback_query_id": "cb-1",
                "data": "needs_edits:concept-1",
                "decided_by": "daisy",
            },
        )

    assert response.status_code == 200
    assert response.json()["current_state"] == "needs_edits"
    assert "UPDATE listings" in fake_db.sql_for(2)
    assert fake_db.params_for(2)["state"] == "needs_edits"
    assert fake_db.params_for(2)["listing_id_1"] == "listing-1"
    assert fake_db.params_for(2)["metadata"]["needs_edits"]["requested_by"] == "daisy"
    assert fake_db.commits == 1


@pytest.mark.asyncio
async def test_callback_queue_legacy_button_is_non_mutating(fake_db):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/callback",
            headers={"X-Token": "test-token"},
            json={
                "callback_query_id": "cb-1",
                "data": "queue:concept-1",
                "decided_by": "daisy",
            },
        )

    assert response.status_code == 200
    assert response.json()["current_state"] == "approval_requested"
    assert fake_db.statements == []
    assert fake_db.commits == 0


@pytest.mark.asyncio
async def test_callback_needs_edits_rejects_already_decided_approval(fake_db):
    fake_db.execute_results = [
        FakeMappingsResult(
            [
                {
                    "approval_id": "approval:concept-1",
                    "concept_id": "concept-1",
                    "listing_id": "listing-1",
                    "design_version_id": "design-v1",
                    "thread_id": "thread-1",
                    "decision": "approve",
                }
            ]
        )
    ]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/callback",
            headers={"X-Token": "test-token"},
            json={
                "callback_query_id": "cb-1",
                "data": "needs_edits:concept-1",
                "decided_by": "daisy",
            },
        )

    assert response.status_code == 409
    assert response.json() == {"detail": "approval already decided"}
    assert len(fake_db.statements) == 1
    assert fake_db.commits == 0


@pytest.mark.asyncio
async def test_callback_needs_edits_requires_approval_listing_id(fake_db):
    fake_db.execute_results = [
        FakeMappingsResult(
            [
                {
                    "approval_id": "approval:concept-1",
                    "concept_id": "concept-1",
                    "listing_id": None,
                    "design_version_id": "design-v1",
                    "thread_id": "thread-1",
                    "decision": None,
                }
            ]
        )
    ]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/callback",
            headers={"X-Token": "test-token"},
            json={
                "callback_query_id": "cb-1",
                "data": "needs_edits:concept-1",
                "decided_by": "daisy",
            },
        )

    assert response.status_code == 409
    assert response.json() == {"detail": "listing context unavailable"}
    assert len(fake_db.statements) == 1
    assert fake_db.commits == 0


@pytest.mark.asyncio
async def test_callback_approve_rejects_packet_marked_needs_edits(fake_db):
    fake_db.execute_results = [
        FakeMappingsResult(
            [
                {
                    "approval_id": "approval:concept-1",
                    "concept_id": "concept-1",
                    "listing_id": "listing-1",
                    "design_version_id": "design-v1",
                    "thread_id": "thread-1",
                    "decision": None,
                }
            ]
        ),
        FakeMappingsResult(
            [
                {
                    "listing_id": "listing-1",
                    "concept_id": "concept-1",
                    "state": "needs_edits",
                    "metadata": {},
                }
            ]
        ),
    ]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/callback",
            headers={"X-Token": "test-token"},
            json={
                "callback_query_id": "cb-1",
                "data": "approve:concept-1",
                "decided_by": "daisy",
            },
        )

    assert response.status_code == 409
    assert response.json() == {"detail": "approval packet needs edits"}
    assert len(fake_db.statements) == 2
    assert fake_db.commits == 0


@pytest.mark.asyncio
async def test_callback_approve_fails_closed_when_listing_context_missing(fake_db):
    fake_db.execute_results = [
        FakeMappingsResult(
            [
                {
                    "approval_id": "approval:concept-1",
                    "concept_id": "concept-1",
                    "listing_id": "listing-1",
                    "design_version_id": "design-v1",
                    "thread_id": "thread-1",
                    "decision": None,
                }
            ]
        ),
        FakeMappingsResult([]),
    ]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/callback",
            headers={"X-Token": "test-token"},
            json={
                "callback_query_id": "cb-1",
                "data": "approve:concept-1",
                "decided_by": "daisy",
            },
        )

    assert response.status_code == 409
    assert response.json() == {"detail": "listing context unavailable"}
    assert len(fake_db.statements) == 2
    assert fake_db.commits == 0


@pytest.mark.asyncio
async def test_callback_approve_requires_approval_listing_id(fake_db):
    fake_db.execute_results = [
        FakeMappingsResult(
            [
                {
                    "approval_id": "approval:concept-1",
                    "concept_id": "concept-1",
                    "listing_id": None,
                    "design_version_id": "design-v1",
                    "thread_id": "thread-1",
                    "decision": None,
                }
            ]
        )
    ]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/callback",
            headers={"X-Token": "test-token"},
            json={
                "callback_query_id": "cb-1",
                "data": "approve:concept-1",
                "decided_by": "daisy",
            },
        )

    assert response.status_code == 409
    assert response.json() == {"detail": "listing context unavailable"}
    assert len(fake_db.statements) == 1
    assert fake_db.commits == 0


@pytest.mark.asyncio
async def test_operator_decide_resumes_workflow_after_approval(mocker, fake_db):
    mocker.patch(
        "pod.approval.api._get_approval_context_for_concept",
        new=AsyncMock(return_value={"thread_id": "thread-123", "decision": None}),
    )

    with respx.mock:
        resume_route = respx.post(
            "http://localhost:8001/workflows/listing/resume"
        ).mock(return_value=httpx.Response(200, json={"current_state": "published"}))

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/operator/approvals/concept-1/decide",
                headers={"X-Token": "test-token"},
                json={"decision": "approve", "decided_by": "daisy"},
            )

    assert response.status_code == 200
    assert response.json()["current_state"] == "approved"
    assert fake_db.commits == 3
    assert resume_route.called
    assert resume_route.calls[0].request.headers["X-Token"] == "test-token"


@pytest.mark.asyncio
async def test_repeated_same_decision_retries_workflow_resume(mocker, fake_db):
    mocker.patch(
        "pod.approval.api._get_approval_context_for_concept",
        new=AsyncMock(return_value={"thread_id": "thread-123", "decision": "approve"}),
    )

    with respx.mock:
        resume_route = respx.post(
            "http://localhost:8001/workflows/listing/resume"
        ).mock(return_value=httpx.Response(200, json={"current_state": "published"}))

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/approvals/callback",
                headers={"X-Token": "test-token"},
                json={
                    "callback_query_id": "cb-1",
                    "data": "approve:concept-1",
                    "decided_by": "daisy",
                },
            )

    assert response.status_code == 200
    assert response.json()["current_state"] == "approved"
    assert len(fake_db.statements) == 2
    assert "UPDATE workflow_resume_outbox" in fake_db.sql_for(0)
    assert fake_db.commits == 2
    assert resume_route.called


@pytest.mark.asyncio
async def test_conflicting_repeated_decision_returns_409(mocker, fake_db):
    mocker.patch(
        "pod.approval.api._get_approval_context_for_concept",
        new=AsyncMock(return_value={"thread_id": "thread-123", "decision": "reject"}),
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/callback",
            headers={"X-Token": "test-token"},
            json={
                "callback_query_id": "cb-1",
                "data": "approve:concept-1",
                "decided_by": "daisy",
            },
        )

    assert response.status_code == 409
    assert response.json() == {"detail": "approval already decided"}
    assert fake_db.statements == []
    assert fake_db.commits == 0


@pytest.mark.asyncio
async def test_callback_returns_404_when_approval_is_missing(fake_db):
    fake_db.execute_result = FakeExecuteResult(rowcount=0)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/approvals/callback",
            headers={"X-Token": "test-token"},
            json={
                "callback_query_id": "cb-1",
                "data": "approve:missing-concept",
                "decided_by": "daisy",
            },
        )

    assert response.status_code == 404
    assert response.json() == {"detail": "pending approval not found"}
    assert fake_db.commits == 0
    assert fake_db.rollbacks == 1


@pytest.mark.asyncio
async def test_get_approval_returns_owner_review_packet(fake_db):
    fake_db.execute_results = [
        FakeMappingsResult(
            [
                {
                    "approval_id": "approval:concept-1",
                    "concept_id": "concept-1",
                    "design_version_id": "design-v1",
                    "thread_id": "thread-1",
                    "decision": None,
                    "decided_by": None,
                }
            ]
        ),
        FakeMappingsResult(
            [
                {
                    "listing_id": "listing-1",
                    "concept_id": "concept-1",
                    "store_id": "store-1",
                    "state": "approval_requested",
                    "metadata": {
                        "rendered_asset_url": "https://r2.example/preview.png",
                        "seo_data": {
                            "title": "Billable Hours Mug",
                            "tags": ["lawyer", "coffee"],
                        },
                        "design_spec": {
                            "product_type": "mug",
                            "template_id": "design-v1",
                        },
                        "policy_decision": {
                            "decision": "pass",
                            "rationale": "clean",
                        },
                        "audit_result": {"readiness": "approve_ready"},
                    },
                }
            ]
        ),
    ]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/operator/approvals/concept-1",
            headers={"X-Token": "test-token"},
        )

    assert response.status_code == 200
    packet = response.json()["review_packet"]
    assert packet["concept_id"] == "concept-1"
    assert packet["workflow_state"] == "approval_requested"
    assert packet["preview_url"] == "https://r2.example/preview.png"
    assert packet["listing_title"] == "Billable Hours Mug"
    assert packet["seo_title"] == "Billable Hours Mug"
    assert packet["tags"] == ["lawyer", "coffee"]
    assert packet["product_type"] == "mug"
    assert packet["template_id"] == "design-v1"
    assert packet["policy_decision"] == "pass"
    assert packet["policy_rationale"] == "clean"
    assert packet["audit_readiness"] == "approve_ready"
    assert packet["evidence_readiness"] == "pending"
    assert packet["risks"] == []
    assert packet["recommended_action"] == "approve"
    assert packet["recommended_action_label"] == "Approve"


@pytest.mark.asyncio
async def test_list_approvals_includes_review_packet_summary(fake_db):
    fake_db.execute_result = FakeMappingsResult(
        [
            {
                "approval_approval_id": "approval:concept-1",
                "approval_concept_id": "concept-1",
                "approval_design_version_id": "design-v1",
                "approval_thread_id": "thread-1",
                "approval_decision": None,
                "listing_listing_id": "listing-1",
                "listing_concept_id": "concept-1",
                "listing_store_id": "store-1",
                "listing_state": "approval_requested",
                "listing_metadata": {
                    "rendered_asset_url": None,
                    "seo_data": {},
                    "policy_decision": {"decision": "review"},
                    "audit_result": {"readiness": "needs_edits"},
                },
            }
        ]
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/operator/approvals",
            params={"store_id": "store-1"},
            headers={"X-Token": "test-token"},
        )

    assert response.status_code == 200
    packet = response.json()["pending_approvals"][0]["review_packet"]
    assert packet["recommended_action"] == "needs_edits"
    assert packet["recommended_action_label"] == "Needs edits"
    assert packet["risks"] == [
        "missing_preview",
        "missing_title",
        "missing_tags",
        "policy_review",
        "audit_needs_edits",
    ]


@pytest.mark.asyncio
async def test_create_owner_edit_draft_merges_manual_patch(fake_db):
    fake_db.execute_results = [
        FakeMappingsResult(
            [
                {
                    "approval_id": "approval:concept-1",
                    "concept_id": "concept-1",
                    "design_version_id": "design-v1",
                    "thread_id": "thread-1",
                    "decision": None,
                    "decided_by": None,
                }
            ]
        ),
        FakeMappingsResult(
            [
                {
                    "listing_id": "listing-1",
                    "concept_id": "concept-1",
                    "store_id": "store-1",
                    "state": "approval_requested",
                    "metadata": {
                        "seo_data": {
                            "title": "Old Title",
                            "tags": ["lawyer"],
                        },
                        "rendered_asset_url": "https://r2.example/preview.png",
                        "policy_decision": {"decision": "pass"},
                        "audit_result": {"readiness": "approve_ready"},
                    },
                }
            ]
        ),
    ]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/operator/approvals/concept-1/edit-draft",
            headers={"X-Token": "test-token"},
            json={
                "requested_by": "daisy",
                "edit_intent": "make title clearer",
                "agent_assist": False,
                "manual_patch": {"seo_data": {"title": "New Title"}},
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "draft"
    assert body["agent"] == {"status": "skipped"}
    assert body["review_packet"]["listing_title"] == "New Title"
    assert body["diff"] == {"seo_data.title": {"old": "Old Title", "new": "New Title"}}
    assert "INSERT INTO owner_edit_drafts" in fake_db.sql_for(2)
    assert fake_db.params_for(2)["base_design_version_id"] == "design-v1"
    assert fake_db.commits == 1


@pytest.mark.asyncio
async def test_create_owner_edit_draft_uses_agent_patch(mocker, fake_db):
    fake_db.execute_results = [
        FakeMappingsResult(
            [
                {
                    "approval_id": "approval:concept-1",
                    "concept_id": "concept-1",
                    "design_version_id": "design-v1",
                    "thread_id": "thread-1",
                    "decision": None,
                }
            ]
        ),
        FakeMappingsResult(
            [
                {
                    "listing_id": "listing-1",
                    "concept_id": "concept-1",
                    "store_id": "store-1",
                    "state": "approval_requested",
                    "metadata": {
                        "seo_data": {"title": "Old Title", "tags": ["lawyer"]},
                        "rendered_asset_url": "https://r2.example/preview.png",
                        "policy_decision": {"decision": "pass"},
                    },
                }
            ]
        ),
    ]

    class FakeHermesOutput:
        confidence_score = 0.91
        result = {
            "proposed_patch": {"seo_data": {"tags": ["lawyer", "gift"]}},
            "questions": ["Keep mug?"],
            "risk_notes": ["No obvious risk"],
        }

    mocker.patch(
        "pod.hermes.invoke.invoke",
        new=AsyncMock(return_value=FakeHermesOutput()),
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/operator/approvals/concept-1/edit-draft",
            headers={"X-Token": "test-token"},
            json={
                "requested_by": "daisy",
                "edit_intent": "improve tags",
                "manual_patch": {},
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["agent"]["status"] == "ok"
    assert body["agent_patch"] == {"seo_data": {"tags": ["lawyer", "gift"]}}
    assert body["review_packet"]["tags"] == ["lawyer", "gift"]


@pytest.mark.asyncio
async def test_submit_owner_edit_draft_applies_revision_and_refreshes_packet(fake_db):
    draft_id = "owner-edit:concept-1:draft-1"
    fake_db.execute_results = [
        FakeMappingsResult(
            [
                {
                    "approval_id": "approval:concept-1",
                    "concept_id": "concept-1",
                    "design_version_id": "design-v1",
                    "thread_id": "thread-1",
                    "decision": None,
                }
            ]
        ),
        FakeMappingsResult(
            [
                {
                    "listing_id": "listing-1",
                    "concept_id": "concept-1",
                    "store_id": "store-1",
                    "state": "approval_requested",
                    "metadata": {
                        "seo_data": {"title": "Old Title", "tags": ["lawyer"]},
                        "rendered_asset_url": "https://r2.example/preview.png",
                    },
                }
            ]
        ),
        FakeMappingsResult(
            [
                {
                    "draft_id": draft_id,
                    "concept_id": "concept-1",
                    "approval_id": "approval:concept-1",
                    "base_listing_id": "listing-1",
                    "base_design_version_id": "design-v1",
                    "status": "draft",
                    "requested_by": "daisy",
                    "edit_intent": "clearer SEO",
                    "merged_metadata": {
                        "seo_data": {
                            "title": "New Title",
                            "tags": ["lawyer", "gift"],
                        },
                        "rendered_asset_url": "https://r2.example/preview.png",
                        "needs_edits": {
                            "requested_by": "daisy",
                            "requested_at": "2026-05-08T12:00:00+00:00",
                        },
                    },
                    "diff": {
                        "seo_data.title": {
                            "old": "Old Title",
                            "new": "New Title",
                        }
                    },
                }
            ]
        ),
    ]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/operator/approvals/concept-1/edit-draft/{draft_id}/submit",
            headers={"X-Token": "test-token"},
            json={"submitted_by": "daisy"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "submitted"
    assert body["review_packet"]["listing_title"] == "New Title"
    assert body["review_packet"]["recommended_action"] == "approve"
    assert body["review_packet"]["needs_edits"] == {}
    assert "UPDATE listings" in fake_db.sql_for(3)
    assert "needs_edits" not in fake_db.params_for(3)["metadata"]
    assert "UPDATE approvals" in fake_db.sql_for(4)
    assert "UPDATE owner_edit_drafts" in fake_db.sql_for(5)
    assert "UPDATE owner_edit_drafts" in fake_db.sql_for(6)
    assert fake_db.commits == 1


@pytest.mark.asyncio
async def test_submit_owner_edit_draft_rejects_stale_base_version(fake_db):
    draft_id = "owner-edit:concept-1:draft-1"
    fake_db.execute_results = [
        FakeMappingsResult(
            [
                {
                    "approval_id": "approval:concept-1",
                    "concept_id": "concept-1",
                    "design_version_id": "owner-edit:concept-1:newer-draft",
                    "thread_id": "thread-1",
                    "decision": None,
                }
            ]
        ),
        FakeMappingsResult(
            [
                {
                    "listing_id": "listing-1",
                    "concept_id": "concept-1",
                    "store_id": "store-1",
                    "state": "approval_requested",
                    "metadata": {
                        "seo_data": {"title": "Newer Title", "tags": ["lawyer"]},
                        "rendered_asset_url": "https://r2.example/preview.png",
                    },
                }
            ]
        ),
        FakeMappingsResult(
            [
                {
                    "draft_id": draft_id,
                    "concept_id": "concept-1",
                    "approval_id": "approval:concept-1",
                    "base_listing_id": "listing-1",
                    "base_design_version_id": "design-v1",
                    "status": "draft",
                    "requested_by": "daisy",
                    "edit_intent": "old edit",
                    "merged_metadata": {
                        "seo_data": {"title": "Old Draft", "tags": ["lawyer"]},
                        "rendered_asset_url": "https://r2.example/preview.png",
                    },
                    "diff": {},
                }
            ]
        ),
    ]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/operator/approvals/concept-1/edit-draft/{draft_id}/submit",
            headers={"X-Token": "test-token"},
            json={"submitted_by": "daisy"},
        )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "edit draft is stale; create a new draft from the latest approval packet"
    )
    assert fake_db.commits == 0
    assert len(fake_db.statements) == 3


@pytest.mark.asyncio
async def test_health_returns_ok(fake_telegram):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_ready_reports_dependency_status(mocker):
    mocker.patch(
        "pod.approval.api.check_database",
        new=AsyncMock(return_value={"status": "ok"}),
    )
    app.dependency_overrides[get_settings] = lambda: FakeSettings()

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/ready")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["checks"]["database"] == {"status": "ok"}
