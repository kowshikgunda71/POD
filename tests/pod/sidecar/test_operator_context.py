import json

import pytest

from pod.sidecar.operator_context import build_live_state, generate_context


def _json_payload_from_snapshot(snapshot: str) -> dict:
    start = snapshot.index("```json") + len("```json")
    end = snapshot.rindex("```")
    return json.loads(snapshot[start:end])


@pytest.mark.asyncio
async def test_build_live_state_uses_read_only_operator_tools():
    snapshot = await build_live_state(store_id="store-test")
    payload = _json_payload_from_snapshot(snapshot)

    assert payload["store_id"] == "store-test"
    assert payload["source"] == "pod.sidecar.operator_tools"

    tool_names = [item["tool"] for item in payload["snapshots"]]
    assert "system_health" in tool_names
    assert "approval_list" in tool_names
    assert "cost_summary" in tool_names
    assert "model_cutover_checklist" in tool_names
    assert "security_self_check" in tool_names
    assert "self_healing_plan" in tool_names
    assert "incident_note" not in tool_names
    assert all(item["ok"] is True for item in payload["snapshots"])


@pytest.mark.asyncio
async def test_generate_context_defaults_to_live_snapshot():
    context = await generate_context(store_id="store-test")

    assert "Snapshot generated from POD read-only operator tools." in context
    assert '"store_id": "store-test"' in context
    assert "Live state fetch not yet wired" not in context
    assert "draft incident notes" in context
