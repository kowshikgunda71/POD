from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def _compose() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text())


def test_dockerfile_runs_approval_api_with_uvicorn():
    dockerfile = (ROOT / "Dockerfile").read_text()

    assert "ghcr.io/astral-sh/uv:python3.12" in dockerfile
    assert "uv sync --frozen" in dockerfile
    assert "pod.approval.api:app" in dockerfile
    assert "--host" in dockerfile
    assert "0.0.0.0" in dockerfile


def test_compose_defines_replicable_local_services():
    compose = (ROOT / "docker-compose.yml").read_text()

    assert "app:" in compose
    assert "postgres:" in compose
    assert "redis:" in compose
    assert "elasticmq:" in compose
    assert "workflow-runner:" in compose
    assert "hermes-api:" in compose
    assert "queue-worker:" in compose
    assert "telegram-bot:" in compose
    assert "pod.workflows.runner:app" in compose
    assert "pod.hermes.api:app" in compose
    assert "pod.queue.worker" in compose
    assert "pod.approval.bot" in compose
    assert "restart: unless-stopped" in compose
    assert "OPENAI_API_KEY=${OPENAI_API_KEY:-docker-local-placeholder}" in compose
    assert "ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY:-docker-local-placeholder}" in compose
    assert "STORE_ID=${STORE_ID:-docker-local-store}" in compose
    assert (
        "INTERNAL_API_TOKEN=${INTERNAL_API_TOKEN:?Set INTERNAL_API_TOKEN in .env}"
        in compose
    )
    assert "docker-local-token" not in compose
    assert (
        "DATABASE_URL=${DATABASE_URL:-postgresql+asyncpg://pod:pod@postgres:5432/pod}"
        in compose
    )
    assert "REDIS_URL=${REDIS_URL:-redis://redis:6379/0}" in compose
    assert (
        "WORKFLOW_RUNNER_API_URL=${WORKFLOW_RUNNER_API_URL:-http://workflow-runner:8000}"
        in compose
    )


def test_compose_worker_services_are_restartable_and_wired_to_dependencies():
    services = _compose()["services"]
    queue_worker = services["queue-worker"]
    telegram_bot = services["telegram-bot"]

    assert queue_worker["profiles"] == ["workers"]
    assert telegram_bot["profiles"] == ["workers"]
    assert queue_worker["restart"] == "unless-stopped"
    assert telegram_bot["restart"] == "unless-stopped"
    assert queue_worker["depends_on"]["workflow-runner"]["condition"] == (
        "service_healthy"
    )
    assert telegram_bot["depends_on"]["app"]["condition"] == "service_healthy"
    assert telegram_bot["depends_on"]["workflow-runner"]["condition"] == (
        "service_healthy"
    )
    assert services["elasticmq"]["volumes"] == [
        "./config/elasticmq.conf:/opt/elasticmq.conf:ro"
    ]


def test_compose_adds_healthchecks_for_http_services():
    compose = (ROOT / "docker-compose.yml").read_text()

    assert "healthcheck:" in compose
    assert "http://localhost:8000/ready" in compose
    assert "depends_on:" in compose


def test_compose_binds_local_ports_to_loopback_only():
    compose = (ROOT / "docker-compose.yml").read_text()

    for port in ("8000", "8001", "8002", "5432", "6379", "9324"):
        assert f'"127.0.0.1:{port}:' in compose
        assert f'      - "{port}:' not in compose


def test_dockerignore_excludes_local_state_and_secrets():
    dockerignore = (ROOT / ".dockerignore").read_text()

    assert ".env" in dockerignore
    assert ".venv" in dockerignore
    assert ".git" in dockerignore
    assert ".worktrees" in dockerignore


def test_elasticmq_config_bootstraps_concept_ingest_fifo_queue():
    config = (ROOT / "config" / "elasticmq.conf").read_text()

    assert '"concept_ingest.fifo"' in config
    assert '"concept_ingest_dlq.fifo"' in config
    assert "deadLettersQueue" in config
    assert "maxReceiveCount = 5" in config
