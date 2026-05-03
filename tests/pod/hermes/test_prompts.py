import pytest
from pod.hermes.prompts import get_system_prompt


def test_all_roles_have_prompts():
    roles = [
        "research_coordinator",
        "design_brief_normalizer",
        "seo_pre_processor",
        "queue_triage",
        "evidence_bundle",
        "runbook_executor",
        "operator_concierge",
        "security_sentinel",
    ]
    for role in roles:
        prompt = get_system_prompt(role)
        assert len(prompt) > 100, f"Prompt too short for role: {role}"


def test_prompts_are_role_specific():
    p1 = get_system_prompt("research_coordinator")
    p2 = get_system_prompt("seo_pre_processor")
    assert p1 != p2


def test_operator_concierge_prompt_requires_human_confirmation():
    prompt = get_system_prompt("operator_concierge")
    assert "APPROVAL CONCIERGE" in prompt
    assert "OPS COPILOT" in prompt
    assert "explicitly confirms" in prompt


def test_security_sentinel_prompt_is_defensive_and_confirm_gated():
    prompt = get_system_prompt("security_sentinel")

    assert "Security Sentinel" in prompt
    assert "defensive" in prompt
    assert "SAFE SELF-HEALING PLAN" in prompt
    assert "require Daisy confirmation" in prompt
    assert "redact secrets" in prompt


def test_unknown_role_raises():
    with pytest.raises(ValueError):
        get_system_prompt("unknown_role")
