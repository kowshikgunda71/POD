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


def test_unknown_role_raises():
    with pytest.raises(ValueError):
        get_tools_for_role("unknown_role")


def test_tools_are_valid_litellm_format():
    tools = get_tools_for_role("queue_triage")
    for tool in tools:
        assert tool["type"] == "function"
        assert "function" in tool
        assert "name" in tool["function"]
