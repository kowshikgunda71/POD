# Local Dev Docker and Session 2 Continuation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the POD project reproducible on any Docker-capable machine and continue non-hardware Session 2 work.

**Architecture:** Add a local-dev Docker Compose stack with the Python app, Postgres, Redis, and ElasticMQ. Keep external platforms out of the stack and inject secrets through `.env`; persist approval decisions in Postgres when the API has a database session.

**Tech Stack:** Docker, Docker Compose, uv, Python 3.12, FastAPI, SQLAlchemy async, Alembic, Postgres 16, Redis 7, ElasticMQ.

---

## File Map

- Create `Dockerfile`: app image using uv and Python 3.12.
- Create `.dockerignore`: keep local venvs, caches, secrets, and worktrees out of images.
- Create `docker-compose.yml`: local app, Postgres, Redis, and ElasticMQ services.
- Create `migrations/versions/0001_initial_schema.py`: reproducible fresh database schema.
- Modify `.env.example`: include container-safe local URLs and local SQS queue URL.
- Modify `README.md`: add local and Docker commands.
- Modify `src/pod/config.py`: expose local SQS queue URL and approval API URL.
- Modify `src/pod/approval/api.py`: insert approval requests and update callback decisions when a DB session is provided.
- Modify `tests/pod/approval/test_api.py`: prove approval persistence behavior.
- Create `tests/test_docker_scaffold.py`: prove Docker scaffold references required services and commands.
- Modify Obsidian `00-Index.md` and `06-Dev-Journal.md`: record Docker replication milestone.

## Tasks

### Task 1: Docker Scaffold

- [ ] Write failing scaffold test checking `Dockerfile`, `.dockerignore`, and `docker-compose.yml`.
- [ ] Run `uv run pytest tests/test_docker_scaffold.py -q` and confirm it fails because files are missing.
- [ ] Add Docker files for app, Postgres, Redis, and ElasticMQ.
- [ ] Run the scaffold test and confirm it passes.

### Task 2: Fresh Database Migration

- [ ] Add `migrations/versions/0001_initial_schema.py` matching `src/pod/db.py`.
- [ ] Run `uv run alembic upgrade head` when a database is available; until then, validate with tests and Docker Compose config.

### Task 3: DB-Backed Approval Persistence

- [ ] Write failing tests for inserting approval requests and updating decisions through injected DB sessions.
- [ ] Run focused approval API tests and confirm failure.
- [ ] Implement a session dependency and persistence helpers in `src/pod/approval/api.py`.
- [ ] Run focused tests and confirm they pass.

### Task 4: Documentation and Obsidian

- [ ] Update `.env.example` with container-safe URLs.
- [ ] Update `README.md` with local and Docker commands.
- [ ] Update Obsidian index and dev journal.

### Task 5: Verification

- [ ] Run `uv run pytest -q`.
- [ ] Run `docker compose config` if Docker is available.
- [ ] Run `docker compose build app` if Docker is available.
