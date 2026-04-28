FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY alembic.ini ./
COPY config ./config
COPY migrations ./migrations
COPY src ./src
COPY tests ./tests

RUN uv sync --frozen --dev

EXPOSE 8000

CMD ["uv", "run", "uvicorn", "pod.approval.api:app", "--host", "0.0.0.0", "--port", "8000"]
