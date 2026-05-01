import pytest

from pod.security.self_check import security_self_check, self_healing_plan


@pytest.mark.asyncio
async def test_security_self_check_reports_expected_shape():
    result = await security_self_check()

    assert result["status"] in {"healthy", "warning", "critical"}
    assert result["scope"] == "standard"
    assert isinstance(result["findings"], list)
    assert "generated_at" in result


@pytest.mark.asyncio
async def test_self_healing_plan_keeps_destructive_actions_manual():
    result = await self_healing_plan(include_commands=False)

    safe_ids = {action["id"] for action in result["safe_auto_actions"]}
    manual_ids = {action["id"] for action in result["manual_confirmation_required"]}

    assert "regenerate_operator_context" in safe_ids
    assert "rotate_tokens" in manual_ids
    assert "reload_hermes_mcp" in manual_ids
    assert "queue_purge" not in safe_ids
    assert "database_write" not in safe_ids
