import contextlib
from datetime import datetime, timezone

import httpx
import respx

from pod.workflows.state import ListingState
from pod.workflows.graph import build_graph
from pod.contracts.evidence import ApprovalRecord
from pod.contracts.hermes import HermesOutput
import pytest

from pod.workflows.nodes import (
    MarketplacePublishResult,
    PartialMarketplacePublishError,
    _publish_to_marketplace,
    _state_with_latest_listing_metadata,
    _listing_metadata,
    approval_node,
    design_brief_node,
    publish_node,
    render_node,
    research_node,
    route_after_hermes_node,
    seo_node,
)


def test_graph_compiles():
    graph = build_graph()
    assert graph is not None


def test_initial_state_shape():
    state = ListingState(
        concept_id="c1", store_id="s1", current_state="concept_ingested"
    )
    assert state["current_state"] == "concept_ingested"
    assert state["concept_id"] == "c1"


def _hermes_output(result: dict, escalation_recommended: bool = False) -> HermesOutput:
    return HermesOutput(
        result=result,
        confidence_score=0.0 if escalation_recommended else 0.9,
        tool_calls_succeeded=["concept_score"],
        tool_calls_failed=["llm_completion"] if escalation_recommended else [],
        reasoning_summary="ok",
        escalation_recommended=escalation_recommended,
        model_used="test-model",
        latency_ms=10,
        cost_usd=0.001,
    )


def test_listing_metadata_keeps_owner_review_context():
    metadata = _listing_metadata(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            concept_data={"title": "Billable Hours"},
            design_spec={"product_type": "mug"},
            rendered_asset_url="https://r2.example/preview.png",
            seo_data={"title": "Billable Hours Mug", "tags": ["lawyer"]},
            policy_decision={"decision": "pass"},
            audit_result={"readiness": "approve_ready"},
            approval_id="approval:concept-1",
            owner_edit={"draft_id": "owner-edit:concept-1:draft-1"},
            hermes_runs=[{"node": "research", "confidence_score": 0.9}],
        )
    )

    assert metadata == {
        "concept_data": {"title": "Billable Hours"},
        "design_spec": {"product_type": "mug"},
        "rendered_asset_url": "https://r2.example/preview.png",
        "seo_data": {"title": "Billable Hours Mug", "tags": ["lawyer"]},
        "policy_decision": {"decision": "pass"},
        "audit_result": {"readiness": "approve_ready"},
        "approval_id": "approval:concept-1",
        "owner_edit": {"draft_id": "owner-edit:concept-1:draft-1"},
        "hermes_runs": [{"node": "research", "confidence_score": 0.9}],
    }


@contextlib.asynccontextmanager
async def _no_db():
    yield None


def _approval_chain(approved_at: datetime | None = None) -> list[ApprovalRecord]:
    return [
        ApprovalRecord(
            approval_id="approval:concept-1",
            decided_by="daisy",
            decision="approve",
            decided_at=approved_at or datetime(2026, 5, 6, 20, 30, tzinfo=timezone.utc),
        )
    ]


def _approval_context() -> dict:
    return {
        "approval_id": "approval:concept-1",
        "concept_id": "concept-1",
        "listing_id": "corr-1",
        "design_version_id": "design-v1",
        "thread_id": "thread-1",
        "decision": "approve",
    }


def _patch_approved_publish_context(
    mocker, approved_at: datetime | None = None
) -> None:
    mocker.patch(
        "pod.workflows.nodes._approval_chain_for_concept",
        return_value=_approval_chain(approved_at),
    )
    mocker.patch(
        "pod.workflows.nodes._approval_context_for_publish",
        return_value=_approval_context(),
    )


def _publish_context(
    *,
    runtime_mode: str = "local",
    marketplace: str = "etsy",
    price: float = 19.99,
    publish_effect: str | None = None,
    external_mutation: bool | None = None,
    etsy_listing_state: str = "draft",
) -> dict:
    if publish_effect is None:
        if runtime_mode == "production":
            publish_effect = (
                f"etsy_{etsy_listing_state}"
                if marketplace == "etsy"
                else f"{marketplace}_live_publish"
            )
        elif runtime_mode == "dry_run":
            publish_effect = "dry_run_published"
        else:
            publish_effect = "mock_published"
    return {
        "runtime_mode": runtime_mode,
        "marketplace": marketplace,
        "price": price,
        "publish_effect": publish_effect,
        "external_mutation": runtime_mode == "production"
        if external_mutation is None
        else external_mutation,
        "etsy_listing_state": etsy_listing_state if marketplace == "etsy" else None,
    }


def _publishable_state(**overrides) -> ListingState:
    state = {
        "concept_id": "concept-1",
        "store_id": "store-1",
        "correlation_id": "corr-1",
        "thread_id": "thread-1",
        "design_spec": {"template_id": "design-v1"},
        "rendered_asset_url": "https://r2.example/render.png",
        "policy_decision": {
            "decision": "pass",
            "rationale": "ok",
            "checked_rules": [],
        },
        "audit_result": {"readiness": "approve_ready"},
        "approval_publish_context": _publish_context(),
    }
    state.update(overrides)
    return ListingState(**state)


async def test_research_node_invokes_hermes_for_concept_research(mocker):
    invoke = mocker.patch(
        "pod.workflows.nodes.invoke",
        return_value=_hermes_output({"rank": 1, "tags": ["billable-hours"]}),
    )

    result = await research_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            correlation_id="corr-1",
            concept_data={"seed": "billable hours joke"},
        )
    )

    hermes_input = invoke.call_args.args[0]
    assert hermes_input.role == "research_coordinator"
    assert hermes_input.store_id == "store-1"
    assert hermes_input.correlation_id == "corr-1"
    assert result["concept_data"] == {"rank": 1, "tags": ["billable-hours"]}
    assert result["current_state"] == "research_complete"
    assert result["hermes_runs"][-1] == {
        "node": "research",
        "role": "research_coordinator",
        "confidence_score": 0.9,
        "escalation_recommended": False,
        "model_used": "test-model",
        "tool_calls_succeeded": ["concept_score"],
        "tool_calls_failed": [],
        "cost_usd": 0.001,
        "latency_ms": 10,
        "turns_used": 1,
    }


async def test_design_brief_node_invokes_hermes_for_design_spec(mocker):
    invoke = mocker.patch(
        "pod.workflows.nodes.invoke",
        return_value=_hermes_output({"design_spec_id": "spec-1"}),
    )

    result = await design_brief_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            correlation_id="corr-1",
            concept_data={"rank": 1},
        )
    )

    hermes_input = invoke.call_args.args[0]
    assert hermes_input.role == "design_brief_normalizer"
    assert result["design_spec"] == {"design_spec_id": "spec-1"}
    assert result["current_state"] == "design_spec_ready"
    assert result["hermes_runs"][-1]["node"] == "design_brief"


async def test_seo_node_invokes_hermes_for_listing_copy(mocker):
    invoke = mocker.patch(
        "pod.workflows.nodes.invoke",
        return_value=_hermes_output(
            {"title": "Billable Hours Mug", "tags": ["lawyer"]}
        ),
    )

    result = await seo_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            correlation_id="corr-1",
            design_spec={"design_spec_id": "spec-1"},
            rendered_asset_url="https://r2.example/render.png",
        )
    )

    hermes_input = invoke.call_args.args[0]
    assert hermes_input.role == "seo_pre_processor"
    assert result["seo_data"] == {"title": "Billable Hours Mug", "tags": ["lawyer"]}
    assert result["current_state"] == "seo_complete"
    assert result["hermes_runs"][-1]["node"] == "seo"


async def test_hermes_node_dead_letters_escalated_output(mocker):
    mocker.patch(
        "pod.workflows.nodes.invoke",
        return_value=_hermes_output(
            {"error_type": "llm_call_failed", "message": "provider timeout"},
            escalation_recommended=True,
        ),
    )

    result = await research_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            correlation_id="corr-1",
            concept_data={"seed": "billable hours joke"},
        )
    )

    assert result["current_state"] == "dead_letter"
    assert result["error"] == "Hermes research_coordinator escalated: provider timeout"
    assert route_after_hermes_node(result) == "halt"


async def test_approval_node_dead_letters_when_delivery_config_missing(mocker):
    class FakeSettings:
        database_url = "postgresql+asyncpg://pod:pod@localhost:5432/pod"
        telegram_chat_id = 0
        approval_api_url = "http://approval.local"
        internal_api_token = "test-token"

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")

    result = await approval_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            correlation_id="corr-1",
            thread_id="thread-1",
        )
    )

    assert result["current_state"] == "dead_letter"
    assert (
        result["error"] == "approval delivery failed: approval delivery not configured"
    )


async def test_approval_node_dead_letters_when_send_fails(mocker):
    class FakeSettings:
        database_url = "postgresql+asyncpg://pod:pod@localhost:5432/pod"
        telegram_chat_id = 12345
        approval_api_url = "http://approval.local"
        internal_api_token = "test-token"

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")

    with respx.mock:
        respx.post("http://approval.local/approvals/send").mock(
            return_value=httpx.Response(500, json={"detail": "telegram down"})
        )
        result = await approval_node(
            ListingState(
                concept_id="concept-1",
                store_id="store-1",
                correlation_id="corr-1",
                thread_id="thread-1",
            )
        )

    assert result["current_state"] == "dead_letter"
    assert result["error"].startswith("approval delivery failed:")


async def test_approval_node_records_requested_state_when_send_succeeds(mocker):
    class FakeSettings:
        database_url = "postgresql+asyncpg://pod:pod@localhost:5432/pod"
        telegram_chat_id = 12345
        approval_api_url = "http://approval.local"
        internal_api_token = "test-token"

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")

    with respx.mock:
        route = respx.post("http://approval.local/approvals/send").mock(
            return_value=httpx.Response(
                200,
                json={"approval_id": "approval:concept-1"},
            )
        )
        result = await approval_node(
            ListingState(
                concept_id="concept-1",
                store_id="store-1",
                correlation_id="corr-1",
                thread_id="thread-1",
                rendered_asset_url="https://r2.example/render.png",
            )
        )

    assert result["current_state"] == "approval_requested"
    assert route.calls[0].request.headers["X-Token"] == "test-token"
    assert route.calls[0].request.content == (
        b'{"chat_id":12345,"concept_id":"concept-1","thread_id":"thread-1",'
        b'"listing_id":"corr-1",'
        b'"design_preview_url":"https://r2.example/render.png",'
        b'"design_version_id":null}'
    )


async def test_publish_node_dead_letters_when_evidence_bundle_fails(mocker):
    mocker.patch(
        "pod.workflows.nodes.build_bundle",
        side_effect=RuntimeError("bundle broken"),
    )
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)

    class FakeSettings:
        store_marketplace = "etsy"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(_publishable_state())

    assert result["current_state"] == "dead_letter"
    assert result["error"].startswith("evidence finalization failed:")


async def test_publish_node_hydrates_latest_listing_metadata_before_bundle(mocker):
    class FakeMappings:
        def __init__(self, rows: list[dict]):
            self.rows = rows

        def first(self):
            return self.rows[0] if self.rows else None

    class FakeMappingsResult:
        def mappings(self):
            return FakeMappings(
                [
                    {
                        "metadata": {
                            "seo_data": {
                                "title": "Edited Title",
                                "tags": ["lawyer", "gift"],
                            },
                            "policy_decision": {
                                "decision": "pass",
                                "rationale": "edited ok",
                                "checked_rules": ["no_blocked_terms"],
                            },
                            "owner_edit": {"draft_id": "owner-edit:concept-1:draft-1"},
                        }
                    }
                ]
            )

    class FakeSession:
        async def execute(self, _statement):
            return FakeMappingsResult()

    @contextlib.asynccontextmanager
    async def fake_db():
        yield FakeSession()

    class FakeBundle:
        evidence_bundle_id = "bundle-1"
        bundle_hash = "hash-1"

    build_bundle = mocker.patch(
        "pod.workflows.nodes.build_bundle",
        return_value=FakeBundle(),
    )
    mocker.patch("pod.workflows.nodes._node_db", fake_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mocker.patch(
        "pod.workflows.nodes._approval_chain_for_concept",
        return_value=_approval_chain(),
    )
    mocker.patch(
        "pod.workflows.nodes._approval_context_for_publish",
        return_value={
            **_approval_context(),
            "design_version_id": "owner-edit:concept-1:draft-1",
        },
    )

    class FakeSettings:
        store_marketplace = "etsy"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(
        _publishable_state(
            seo_data={"title": "Old Title"},
        )
    )

    assert result["current_state"] == "mock_published"
    assert result["seo_data"] == {"title": "Edited Title", "tags": ["lawyer", "gift"]}
    assert result["owner_edit"] == {"draft_id": "owner-edit:concept-1:draft-1"}
    assert build_bundle.call_args.kwargs["policy_decision"].rationale == "edited ok"


@pytest.mark.asyncio
async def test_listing_metadata_hydration_uses_correlation_id_not_marketplace_id():
    class FakeMappings:
        def first(self):
            return None

    class FakeResult:
        def mappings(self):
            return FakeMappings()

    class FakeSession:
        def __init__(self):
            self.statement = None

        async def execute(self, statement):
            self.statement = statement
            return FakeResult()

    session = FakeSession()

    await _state_with_latest_listing_metadata(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            correlation_id="corr-1",
            listing_id="etsy-listing-123",
        ),
        session,
    )

    compiled = session.statement.compile()
    assert compiled.params["listing_id_1"] == "corr-1"


@pytest.mark.asyncio
async def test_publish_node_builds_bundle_with_approval_chain_and_real_timestamps(
    mocker,
):
    approved_at = datetime(2026, 5, 6, 20, 30, tzinfo=timezone.utc)
    approval_chain = _approval_chain(approved_at)
    build_bundle = mocker.patch(
        "pod.workflows.nodes.build_bundle",
        return_value=mocker.MagicMock(evidence_bundle_id="bundle-1", bundle_hash="abc"),
    )
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)
    mocker.patch(
        "pod.workflows.nodes._approval_chain_for_concept",
        return_value=approval_chain,
    )
    mocker.patch(
        "pod.workflows.nodes._approval_context_for_publish",
        return_value=_approval_context(),
    )

    class FakeSettings:
        store_marketplace = "etsy"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(
        _publishable_state(
            concept_created_at="2026-05-06T19:00:00+00:00",
            design_rendered_at="2026-05-06T19:45:00+00:00",
        )
    )

    timestamps = build_bundle.call_args.kwargs["timestamps"]
    assert result["current_state"] == "mock_published"
    assert build_bundle.call_args.kwargs["approval_chain"] == approval_chain
    assert timestamps.concept_created == datetime(
        2026, 5, 6, 19, 0, tzinfo=timezone.utc
    )
    assert timestamps.design_rendered == datetime(
        2026, 5, 6, 19, 45, tzinfo=timezone.utc
    )
    assert timestamps.approved == approved_at
    assert timestamps.published > approved_at


@pytest.mark.asyncio
async def test_publish_node_uses_mock_state_when_etsy_not_configured(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mocker.patch(
        "pod.workflows.nodes.build_bundle",
        return_value=mocker.MagicMock(evidence_bundle_id="bundle-1", bundle_hash="abc"),
    )
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)

    class FakeSettings:
        store_marketplace = "etsy"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(_publishable_state())

    assert result["current_state"] == "mock_published"
    assert result["listing_id"].startswith("mock-etsy-")


@pytest.mark.asyncio
async def test_publish_node_fails_closed_without_matching_approval(mocker):
    publish = mocker.patch("pod.workflows.nodes._publish_to_marketplace")
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)
    mocker.patch("pod.workflows.nodes._approval_chain_for_concept", return_value=[])
    mocker.patch("pod.workflows.nodes._approval_context_for_publish", return_value={})

    class FakeSettings:
        store_marketplace = "etsy"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(
        _publishable_state(
            approval_publish_context=_publish_context(marketplace="shopify")
        )
    )

    assert result["current_state"] == "dead_letter"
    assert result["error"] == "publish failed: missing current approved approval"
    publish.assert_not_called()


@pytest.mark.asyncio
async def test_publish_node_uses_mock_state_when_shopify_not_configured(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mocker.patch(
        "pod.workflows.nodes.build_bundle",
        return_value=mocker.MagicMock(evidence_bundle_id="bundle-1", bundle_hash="abc"),
    )
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)

    class FakeSettings:
        store_marketplace = "shopify"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(
        _publishable_state(
            approval_publish_context=_publish_context(marketplace="shopify")
        )
    )

    assert result["current_state"] == "mock_published"
    assert result["listing_id"].startswith("mock-shopify-")


@pytest.mark.asyncio
async def test_publish_node_uses_dry_run_state_when_runtime_is_dry_run(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mocker.patch(
        "pod.workflows.nodes.build_bundle",
        return_value=mocker.MagicMock(evidence_bundle_id="bundle-1", bundle_hash="abc"),
    )
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)

    class FakeSettings:
        runtime_mode = "dry_run"
        store_marketplace = "etsy"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(
        _publishable_state(
            approval_publish_context=_publish_context(runtime_mode="dry_run")
        )
    )

    assert result["current_state"] == "dry_run_published"
    assert result["listing_id"].startswith("mock-etsy-")


@pytest.mark.asyncio
async def test_publish_node_rejects_changed_approval_publish_context(mocker):
    publish = mocker.patch("pod.workflows.nodes._publish_to_marketplace")
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)

    class FakeSettings:
        runtime_mode = "dry_run"
        store_marketplace = "etsy"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(_publishable_state())

    assert result["current_state"] == "dead_letter"
    assert result["error"] == "publish failed: approval publish context changed"
    publish.assert_not_called()


@pytest.mark.asyncio
async def test_publish_node_production_missing_etsy_credentials_dead_letters(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    build_bundle = mocker.patch("pod.workflows.nodes.build_bundle")
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)

    class FakeSettings:
        runtime_mode = "production"
        store_marketplace = "etsy"
        etsy_client_id = ""
        etsy_client_secret = ""
        etsy_access_token = ""
        etsy_shop_id = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(
        _publishable_state(
            rendered_asset_url="https://cdn.example.com/concept-1.png",
            approval_publish_context=_publish_context(runtime_mode="production"),
        )
    )

    assert result["current_state"] == "dead_letter"
    assert "Etsy credentials are required" in result["error"]
    build_bundle.assert_not_called()


@pytest.mark.asyncio
async def test_publish_node_dead_letters_when_marketplace_id_persist_fails(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)
    mocker.patch(
        "pod.workflows.nodes._publish_to_marketplace",
        return_value=MarketplacePublishResult(
            listing_id="etsy-123",
            idempotency_key="idem-123",
            dry_run=False,
        ),
    )
    persist_calls = []

    async def fake_persist(state, _session, *, fail_loud=False):
        persist_calls.append((state, fail_loud))
        if fail_loud:
            raise RuntimeError("listing metadata insert failed")

    mocker.patch("pod.workflows.nodes._persist_listing", side_effect=fake_persist)
    build_bundle = mocker.patch("pod.workflows.nodes.build_bundle")

    class FakeSettings:
        runtime_mode = "production"
        store_marketplace = "etsy"
        etsy_client_id = "etsy-client"
        etsy_client_secret = "etsy-secret"
        etsy_access_token = "etsy-token"
        etsy_shop_id = "shop-1"
        etsy_listing_state = "draft"

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(
        _publishable_state(
            rendered_asset_url="https://cdn.example.com/concept-1.png",
            approval_publish_context=_publish_context(runtime_mode="production"),
        )
    )

    assert result["current_state"] == "dead_letter"
    assert result["error"] == "publish failed: listing metadata insert failed"
    assert result["listing_id"] == "etsy-123"
    assert result["publish_idempotency_key"] == "idem-123"
    assert persist_calls[0][0]["listing_id"] == "etsy-123"
    assert persist_calls[0][1] is True
    assert persist_calls[-1][0]["listing_id"] == "etsy-123"
    assert persist_calls[-1][0]["publish_idempotency_key"] == "idem-123"
    assert persist_calls[-1][1] is False
    build_bundle.assert_not_called()


@pytest.mark.asyncio
async def test_publish_node_preserves_partial_marketplace_id_when_followup_fails(
    mocker,
):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)
    mocker.patch(
        "pod.workflows.nodes._publish_to_marketplace",
        side_effect=PartialMarketplacePublishError(
            "Etsy listing created but activation failed: activate down",
            listing_id="etsy-123",
            idempotency_key="idem-123",
        ),
    )
    persist = mocker.patch("pod.workflows.nodes._persist_listing")
    build_bundle = mocker.patch("pod.workflows.nodes.build_bundle")

    class FakeSettings:
        runtime_mode = "production"
        store_marketplace = "etsy"

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(
        _publishable_state(
            rendered_asset_url="https://cdn.example.com/concept-1.png",
            approval_publish_context=_publish_context(runtime_mode="production"),
        )
    )

    assert result["current_state"] == "dead_letter"
    assert result["listing_id"] == "etsy-123"
    assert result["publish_idempotency_key"] == "idem-123"
    assert "activation failed" in result["error"]
    assert persist.call_args.args[0]["listing_id"] == "etsy-123"
    assert persist.call_args.kwargs["fail_loud"] is True
    build_bundle.assert_not_called()


@pytest.mark.asyncio
async def test_publish_node_recovery_required_when_evidence_persist_fails(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)
    mocker.patch(
        "pod.workflows.nodes.build_bundle",
        return_value=mocker.MagicMock(evidence_bundle_id="bundle-1", bundle_hash="abc"),
    )
    mocker.patch(
        "pod.workflows.nodes.persist_bundle",
        side_effect=RuntimeError("db evidence insert failed"),
    )
    upload_bundle = mocker.patch("pod.workflows.nodes.upload_bundle_to_r2")

    class FakeSettings:
        runtime_mode = "production"
        store_marketplace = "etsy"
        etsy_client_id = "etsy-client"
        etsy_client_secret = "etsy-secret"
        etsy_access_token = "etsy-token"
        etsy_shop_id = "shop-1"
        etsy_listing_state = "draft"

    etsy_client = mocker.AsyncMock()
    etsy_client.create_listing.return_value = {"listing_id": 123}
    mocker.patch("pod.workflows.nodes.EtsyClient", return_value=etsy_client)
    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(
        _publishable_state(
            rendered_asset_url="https://cdn.example.com/concept-1.png",
            approval_publish_context=_publish_context(runtime_mode="production"),
        )
    )

    assert result["current_state"] == "publish_recovery_required"
    assert result["listing_id"] == "123"
    assert result["evidence_error"] == "db evidence insert failed"
    upload_bundle.assert_not_called()


@pytest.mark.asyncio
async def test_publish_node_raises_when_recovery_required_persist_fails(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)
    mocker.patch(
        "pod.workflows.nodes.build_bundle",
        return_value=mocker.MagicMock(evidence_bundle_id="bundle-1", bundle_hash="abc"),
    )
    mocker.patch(
        "pod.workflows.nodes.persist_bundle",
        side_effect=RuntimeError("db evidence insert failed"),
    )
    upload_bundle = mocker.patch("pod.workflows.nodes.upload_bundle_to_r2")

    async def fake_persist(state, _session, *, fail_loud=False):
        if state.get("current_state") == "publish_recovery_required" and fail_loud:
            raise RuntimeError("recovery state insert failed")

    mocker.patch("pod.workflows.nodes._persist_listing", side_effect=fake_persist)

    class FakeSettings:
        runtime_mode = "production"
        store_marketplace = "etsy"
        etsy_client_id = "etsy-client"
        etsy_client_secret = "etsy-secret"
        etsy_access_token = "etsy-token"
        etsy_shop_id = "shop-1"
        etsy_listing_state = "draft"

    etsy_client = mocker.AsyncMock()
    etsy_client.create_listing.return_value = {"listing_id": 123}
    mocker.patch("pod.workflows.nodes.EtsyClient", return_value=etsy_client)
    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    with pytest.raises(RuntimeError, match="recovery state insert failed"):
        await publish_node(
            _publishable_state(
                rendered_asset_url="https://cdn.example.com/concept-1.png",
                approval_publish_context=_publish_context(runtime_mode="production"),
            )
        )

    upload_bundle.assert_not_called()


@pytest.mark.asyncio
async def test_publish_node_raises_when_final_published_persist_fails(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)
    mocker.patch(
        "pod.workflows.nodes._publish_to_marketplace",
        return_value=MarketplacePublishResult(
            listing_id="etsy-123",
            idempotency_key="idem-123",
            dry_run=False,
        ),
    )
    mocker.patch(
        "pod.workflows.nodes.build_bundle",
        return_value=mocker.MagicMock(evidence_bundle_id="bundle-1", bundle_hash="abc"),
    )
    mocker.patch("pod.workflows.nodes.persist_bundle")
    mocker.patch("pod.workflows.nodes.upload_bundle_to_r2")

    async def fake_persist(state, _session, *, fail_loud=False):
        if state.get("current_state") == "published" and fail_loud:
            raise RuntimeError("published state insert failed")

    mocker.patch("pod.workflows.nodes._persist_listing", side_effect=fake_persist)

    class FakeSettings:
        runtime_mode = "production"
        store_marketplace = "etsy"

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    with pytest.raises(RuntimeError, match="published state insert failed"):
        await publish_node(
            _publishable_state(
                rendered_asset_url="https://cdn.example.com/concept-1.png",
                approval_publish_context=_publish_context(runtime_mode="production"),
            )
        )


@pytest.mark.asyncio
async def test_publish_node_passes_store_marketplace_to_build_bundle(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mock_build = mocker.patch(
        "pod.workflows.nodes.build_bundle",
        return_value=mocker.MagicMock(evidence_bundle_id="bundle-1", bundle_hash="abc"),
    )
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )
    _patch_approved_publish_context(mocker)

    class FakeSettings:
        store_marketplace = "shopify"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    await publish_node(
        _publishable_state(
            approval_publish_context=_publish_context(marketplace="shopify")
        )
    )

    call_kwargs = mock_build.call_args
    assert call_kwargs.kwargs["marketplace"] == "shopify"


@pytest.mark.asyncio
async def test_publish_to_marketplace_raises_when_etsy_response_has_no_listing_id(
    mocker,
):
    class FakeSettings:
        store_marketplace = "etsy"
        etsy_client_id = "etsy-client"
        etsy_client_secret = "etsy-secret"
        etsy_access_token = "etsy-token"
        etsy_shop_id = "shop-1"
        etsy_listing_state = "active"

    etsy_client = mocker.AsyncMock()
    etsy_client.create_listing.return_value = {}
    mocker.patch("pod.workflows.nodes.EtsyClient", return_value=etsy_client)

    with pytest.raises(RuntimeError, match="missing listing_id"):
        await _publish_to_marketplace(
            ListingState(
                concept_id="concept-1",
                store_id="store-1",
                seo_data={"title": "Lawyer Mug", "tags": ["lawyer"]},
            ),
            FakeSettings(),
        )

    etsy_client.create_listing.assert_called_once()
    etsy_client.activate_listing.assert_not_called()


@pytest.mark.asyncio
async def test_publish_to_marketplace_activates_etsy_listing_when_configured(mocker):
    class FakeSettings:
        store_marketplace = "etsy"
        etsy_client_id = "etsy-client"
        etsy_client_secret = "etsy-secret"
        etsy_access_token = "etsy-token"
        etsy_shop_id = "shop-1"
        etsy_listing_state = "active"

    etsy_client = mocker.AsyncMock()
    etsy_client.create_listing.return_value = {"listing_id": 123}
    mocker.patch("pod.workflows.nodes.EtsyClient", return_value=etsy_client)

    result = await _publish_to_marketplace(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            seo_data={"title": "Lawyer Mug", "tags": ["lawyer"]},
        ),
        FakeSettings(),
    )

    assert result.listing_id == "123"
    etsy_client.create_listing.assert_called_once()
    etsy_client.activate_listing.assert_called_once_with("123")


@pytest.mark.asyncio
async def test_publish_to_marketplace_preserves_etsy_id_when_activation_fails(mocker):
    class FakeSettings:
        store_marketplace = "etsy"
        etsy_client_id = "etsy-client"
        etsy_client_secret = "etsy-secret"
        etsy_access_token = "etsy-token"
        etsy_shop_id = "shop-1"
        etsy_listing_state = "active"

    etsy_client = mocker.AsyncMock()
    etsy_client.create_listing.return_value = {"listing_id": 123}
    etsy_client.activate_listing.side_effect = RuntimeError("activation down")
    mocker.patch("pod.workflows.nodes.EtsyClient", return_value=etsy_client)

    with pytest.raises(PartialMarketplacePublishError) as exc:
        await _publish_to_marketplace(
            ListingState(
                concept_id="concept-1",
                store_id="store-1",
                seo_data={"title": "Lawyer Mug", "tags": ["lawyer"]},
            ),
            FakeSettings(),
        )

    assert exc.value.listing_id == "123"
    assert "activation failed" in str(exc.value)


@pytest.mark.asyncio
async def test_publish_to_marketplace_uses_printify_catalog_settings(mocker):
    class FakeSettings:
        store_marketplace = "printify"
        printify_api_key = "printify-token"
        printify_shop_id = "shop-1"
        printify_blueprint_id = 99
        printify_print_provider_id = 88

    printify_client = mocker.AsyncMock()
    printify_client.upload_image.return_value = {"id": "image-123"}
    printify_client.create_product.return_value = {"id": "product-123"}
    mocker.patch("pod.workflows.nodes.PrintifyClient", return_value=printify_client)

    result = await _publish_to_marketplace(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            seo_data={"title": "Lawyer Mug", "tags": ["lawyer"]},
        ),
        FakeSettings(),
    )

    assert result.listing_id == "product-123"
    printify_client.create_product.assert_called_once_with(
        title="Lawyer Mug",
        blueprint_id=99,
        print_provider_id=88,
        variants=[],
        print_areas=[],
        idempotency_key=result.idempotency_key,
    )
    printify_client.upload_image.assert_called_once()
    printify_client.publish_product.assert_called_once_with("product-123")


@pytest.mark.asyncio
async def test_publish_to_marketplace_preserves_printify_id_when_publish_fails(
    mocker,
):
    class FakeSettings:
        store_marketplace = "printify"
        printify_api_key = "printify-token"
        printify_shop_id = "shop-1"
        printify_blueprint_id = 99
        printify_print_provider_id = 88

    printify_client = mocker.AsyncMock()
    printify_client.upload_image.return_value = {"id": "image-123"}
    printify_client.create_product.return_value = {"id": "product-123"}
    printify_client.publish_product.side_effect = RuntimeError("publish down")
    mocker.patch("pod.workflows.nodes.PrintifyClient", return_value=printify_client)

    with pytest.raises(PartialMarketplacePublishError) as exc:
        await _publish_to_marketplace(
            ListingState(
                concept_id="concept-1",
                store_id="store-1",
                seo_data={"title": "Lawyer Mug", "tags": ["lawyer"]},
            ),
            FakeSettings(),
        )

    assert exc.value.listing_id == "product-123"
    assert "publish failed" in str(exc.value)


@pytest.mark.asyncio
async def test_publish_to_marketplace_preserves_shopify_id_when_publish_fails(mocker):
    class FakeSettings:
        store_marketplace = "shopify"
        shopify_access_token = "shopify-token"
        shopify_store_domain = "shop.example"
        shopify_publication_ids = "pub-1"

    shopify_client = mocker.AsyncMock()
    shopify_client.create_product.return_value = "gid://shopify/Product/123"
    shopify_client.publish_product.side_effect = RuntimeError("publish down")
    mocker.patch("pod.workflows.nodes.ShopifyClient", return_value=shopify_client)

    with pytest.raises(PartialMarketplacePublishError) as exc:
        await _publish_to_marketplace(
            ListingState(
                concept_id="concept-1",
                store_id="store-1",
                seo_data={"title": "Lawyer Mug", "tags": ["lawyer"]},
            ),
            FakeSettings(),
        )

    assert exc.value.listing_id == "gid://shopify/Product/123"
    assert "publish failed" in str(exc.value)


@pytest.mark.asyncio
async def test_render_node_sets_placeholder_url_when_canva_not_configured(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")

    class FakeSettings:
        canva_access_token = ""
        r2_access_key_id = ""
        r2_endpoint_url = ""

    mocker.patch(
        "pod.workflows.nodes.Settings",
        return_value=FakeSettings(),
    )

    result = await render_node(ListingState(concept_id="concept-1", store_id="store-1"))

    assert result["current_state"] == "design_rendered"
    assert (
        result["rendered_asset_url"] == "https://placeholder.pod/assets/concept-1.png"
    )


@pytest.mark.asyncio
async def test_render_node_calls_canva_when_configured(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")

    class FakeSettings:
        canva_access_token = "canva-token"
        r2_access_key_id = ""
        r2_endpoint_url = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    mock_canva = mocker.AsyncMock()
    mock_canva.export_design.return_value = {
        "urls": ["https://canva.com/exports/concept-1.png"]
    }
    mocker.patch(
        "pod.workflows.nodes.CanvaClient",
        return_value=mock_canva,
    )

    result = await render_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            design_spec={"template_id": "tmpl-abc"},
        )
    )

    assert result["current_state"] == "design_rendered"
    assert result["rendered_asset_url"] == "https://canva.com/exports/concept-1.png"
    mock_canva.export_design.assert_called_once_with(design_id="tmpl-abc")
