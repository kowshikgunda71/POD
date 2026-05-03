import pytest
from datetime import datetime, timezone
from pod.contracts.hermes import HermesInput, HermesOutput
from pod.contracts.queue import QueueMessage
from pod.contracts.audit import HermesAuditRow
from pod.contracts.evidence import EvidenceBundle, PolicyDecision, BundleTimestamps


def now():
    return datetime.now(timezone.utc)


def test_hermes_input_valid():
    inp = HermesInput(
        role="research_coordinator",
        task_prompt="Find law humor concepts",
        store_id="store-abc",
        correlation_id="corr-001",
    )
    assert inp.role == "research_coordinator"
    assert inp.context_refs == []


def test_hermes_input_accepts_new_pod_skill_refs():
    inp = HermesInput(
        role="operator_concierge",
        task_prompt="Audit this listing and plan model cutover",
        store_id="store-abc",
        correlation_id="corr-skills",
        skill_refs=[
            "listing_quality_auditor",
            "model_cutover_planner",
            "hermes_skills_curator",
        ],
    )

    assert inp.skill_refs == [
        "listing_quality_auditor",
        "model_cutover_planner",
        "hermes_skills_curator",
    ]


def test_hermes_input_accepts_security_sentinel_role():
    inp = HermesInput(
        role="security_sentinel",
        task_prompt="Run a sidecar security check and produce a safe healing plan.",
        store_id="store-abc",
        correlation_id="corr-security",
        skill_refs=["security_sentinel"],
    )

    assert inp.role == "security_sentinel"
    assert inp.skill_refs == ["security_sentinel"]


def test_hermes_input_rejects_empty_prompt():
    with pytest.raises(Exception):
        HermesInput(
            role="queue_triage", task_prompt="", store_id="s", correlation_id="c"
        )


def test_hermes_output_confidence_bounds():
    with pytest.raises(Exception):
        HermesOutput(
            result={},
            confidence_score=1.5,
            tool_calls_succeeded=[],
            tool_calls_failed=[],
            reasoning_summary="x",
            escalation_recommended=False,
            model_used="test",
            latency_ms=100,
            cost_usd=0.0,
        )


def test_queue_message_valid():
    msg = QueueMessage(
        message_id="01H1234",
        queue_name="concept_ingest",
        correlation_id="corr-001",
        payload={"concept_id": "c1"},
        enqueued_at=now(),
    )
    assert msg.attempt == 1
    assert msg.schema_version == 1


def test_hermes_audit_row_has_ulid():
    row = HermesAuditRow(
        correlation_id="corr-001",
        role="evidence_bundle",
        model_used="deepinfra/Qwen3.5-35B-A3B",
        tools_offered=["r2_fetch_refs"],
        tools_called=["r2_fetch_refs"],
        tools_succeeded=["r2_fetch_refs"],
        tools_failed=[],
        confidence_score=0.9,
        escalation_recommended=False,
        input_tokens=100,
        output_tokens=50,
        cost_usd=0.002,
        latency_ms=800,
        timestamp=now(),
        reasoning_summary_hash="abc123",
    )
    assert row.audit_id


def test_evidence_bundle_has_id_and_r2_key():
    bundle = EvidenceBundle(
        concept_id="c1",
        store_id="s1",
        listing_id="L1",
        marketplace="etsy",
        approval_chain=[],
        asset_hashes={"https://r2/img.png": "sha256abc"},
        policy_decision=PolicyDecision(
            decision="pass", rationale="ok", checked_rules=["rule1"]
        ),
        hermes_audit_refs=["audit-001"],
        timestamps=BundleTimestamps(
            concept_created=now(),
            design_rendered=now(),
            approved=now(),
            published=now(),
        ),
        bundle_hash="sha256bundle",
        r2_key="cf-r2://evidence/s1/bundle1.json",
    )
    assert bundle.evidence_bundle_id
    assert bundle.r2_key.startswith("cf-r2://")
