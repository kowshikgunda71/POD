import pytest
from pod.hermes.tools import get_tools_for_role


def test_research_coordinator_tools():
    tools = get_tools_for_role("research_coordinator")
    names = [t["function"]["name"] for t in tools]
    assert "obsidian_write" in names
    assert "concept_score" in names


def test_evidence_bundle_tools():
    tools = get_tools_for_role("evidence_bundle")
    names = [t["function"]["name"] for t in tools]
    assert "r2_fetch_refs" in names
    assert "hash_verify" in names


def test_operator_concierge_tools_are_read_or_confirmation_oriented():
    tools = get_tools_for_role("operator_concierge")
    names = [t["function"]["name"] for t in tools]
    assert "system_health" in names
    assert "approval_list" in names
    assert "approval_lookup" in names
    assert "incident_note" not in names
    assert "listing_quality_audit" in names
    assert "model_cutover_checklist" in names
    assert "security_self_check" in names
    assert "self_healing_plan" in names
    assert "queue_pause" not in names


def test_security_sentinel_tools_are_defensive_only():
    tools = get_tools_for_role("security_sentinel")
    names = [t["function"]["name"] for t in tools]

    assert "security_self_check" in names
    assert "self_healing_plan" in names
    assert "system_health" in names
    assert "audit_tail" in names
    assert "queue_pause" not in names
    assert "pg_query" not in names
    assert "incident_note" not in names


def test_unknown_role_raises():
    with pytest.raises(ValueError):
        get_tools_for_role("unknown_role")


def test_tools_are_valid_litellm_format():
    tools = get_tools_for_role("queue_triage")
    for tool in tools:
        assert tool["type"] == "function"
        assert "function" in tool
        assert "name" in tool["function"]
