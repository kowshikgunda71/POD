from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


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
    assert "pod.workflows.runner:app" in compose
    assert "pod.hermes.api:app" in compose
    assert "DEEPINFRA_API_KEY=docker-local-placeholder" in compose
    assert "ANTHROPIC_API_KEY=docker-local-placeholder" in compose
    assert "STORE_ID=docker-local-store" in compose
    assert "INTERNAL_API_TOKEN=docker-local-token" in compose
    assert "DATABASE_URL=postgresql+asyncpg://pod:pod@postgres:5432/pod" in compose
    assert "REDIS_URL=redis://redis:6379/0" in compose


def test_compose_adds_healthchecks_for_http_services():
    compose = (ROOT / "docker-compose.yml").read_text()

    assert "healthcheck:" in compose
    assert "http://localhost:8000/health" in compose
    assert "depends_on:" in compose


def test_dockerignore_excludes_local_state_and_secrets():
    dockerignore = (ROOT / ".dockerignore").read_text()

    assert ".env" in dockerignore
    assert ".venv" in dockerignore
    assert ".git" in dockerignore
    assert ".worktrees" in dockerignore
