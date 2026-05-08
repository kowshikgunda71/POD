from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_deploy_workflow_runs_protected_surface_smoke_script():
    deploy = (ROOT / ".github" / "workflows" / "deploy.yml").read_text()

    assert "scripts/deploy_smoke.sh" in deploy
    assert ". ./.env" in deploy
    assert "docker compose --profile workers up -d" in deploy


def test_deploy_smoke_checks_auth_mcp_migrations_and_local_infra():
    smoke = (ROOT / "scripts" / "deploy_smoke.sh").read_text()

    assert "INTERNAL_API_TOKEN is required" in smoke
    assert "http://localhost:8002/mcp" in smoke
    assert 'unauthorized_code}" != "401"' in smoke
    assert "security_self_check" in smoke
    assert "0007_expand_listing_state_constraint" in smoke
    assert "queue-worker telegram-bot" in smoke or "queue-worker" in smoke
    assert "socket.create_connection" in smoke
