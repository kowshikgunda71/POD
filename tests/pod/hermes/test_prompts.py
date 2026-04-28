import pytest
from pod.hermes.prompts import get_system_prompt


def test_all_roles_have_prompts():
    roles = [
        "research_coordinator", "design_brief_normalizer", "seo_pre_processor",
        "queue_triage", "evidence_bundle", "runbook_executor",
    ]
    for role in roles:
        prompt = get_system_prompt(role)
        assert len(prompt) > 100, f"Prompt too short for role: {role}"


def test_prompts_are_role_specific():
    p1 = get_system_prompt("research_coordinator")
    p2 = get_system_prompt("seo_pre_processor")
    assert p1 != p2


def test_unknown_role_raises():
    with pytest.raises(ValueError):
        get_system_prompt("unknown_role")
