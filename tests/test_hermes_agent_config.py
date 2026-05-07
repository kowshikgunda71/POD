from pathlib import Path

from pod.sidecar.operator_tools import OPERATOR_MCP_TOOLS


ROOT = Path(__file__).resolve().parents[1]


def test_hermes_mcp_config_uses_documented_allowlisted_shape():
    config = (ROOT / "hermes-agent-config" / "mcp.yaml").read_text()

    assert "mcp_servers:" in config
    assert "mcpServers:" not in config
    assert "headers:" in config
    assert "X-Token: replace_with_generated_internal_token_32_chars_min" in config
    assert "docker-local-token" not in config
    assert "resources: false" in config
    assert "prompts: false" in config

    for tool in OPERATOR_MCP_TOOLS:
        assert f"- {tool['name']}" in config

    assert "- incident_note" not in config
    assert "- security_self_check" in config
    assert "- self_healing_plan" in config
