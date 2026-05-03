# CI/CD Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stand up a $0 GitHub Actions CI/CD pipeline — tests on every push, one-click manual deploy to the M5 Ultra via a self-hosted runner.

**Architecture:** Self-hosted GitHub Actions runner installed on the M5 Ultra polls GitHub outbound (no open ports). A CI workflow runs ruff + pytest + pyright on every push. A manual `workflow_dispatch` deploy workflow rebuilds containers on the hardware in two phases: infra first, then migrations, then app services.

**Tech Stack:** GitHub Actions, Docker Compose, uv, ruff, pyright, pytest, Alembic, Telegram Bot API

**Implementation status (2026-05-03):** Tasks 1-5 are implemented in the repo and committed locally. Follow-up fixes are now implemented: deploy migrations run inside Docker, compose env values interpolate real `.env`/secret values, the test stack runs Alembic before pytest, and `make test` cleans up after failures. Local verification passed for `uv sync --dev`, ruff check/format, YAML parsing via Ruby, Alembic history, and `uv run pytest` (85 passed). `uv run pyright src/` still reports the known baseline 30 errors and remains warning-only in CI. Docker compose verification is pending because `docker` is not installed or not on PATH on the current machine. Push is still pending.

> **Before starting:** Replace every occurrence of `<your-org>/<repo>` in this plan with your actual GitHub repository path (e.g. `kowshik/pod`). It appears in Tasks 3, 4, 6, and 7.

---

## File Map

| File | Action | Responsibility |
|------|--------|----------------|
| `pyproject.toml` | Modify | Add `ruff` and `pyright` to dev dependencies |
| `docker-compose.test.yml` | Create | Ephemeral test stack — real Postgres/Redis/ElasticMQ, tmpfs volumes, no exposed ports |
| `.github/workflows/ci.yml` | Create | CI: lint → format check → pytest → type check on every push |
| `.github/workflows/deploy.yml` | Create | Deploy: build → infra up → migrate → app up → healthcheck → Telegram notify |
| `Makefile` | Create | Local shortcuts: `make test`, `make lint`, `make format`, `make deploy` |

---

## Task 1: Add ruff and pyright to dev dependencies

**Files:**
- Modify: `pyproject.toml`

- [x] **Step 1: Add ruff and pyright to the dev dependency group**

Open `pyproject.toml` and update `[dependency-groups]` to:

```toml
[dependency-groups]
dev = [
    "pytest>=9.0.3",
    "pytest-asyncio>=1.3.0",
    "pytest-mock>=3.15.1",
    "respx>=0.23.1",
    "ruff>=0.9.0",
    "pyright>=1.1.390",
]
```

- [x] **Step 2: Sync the lockfile**

```bash
uv sync --dev
```

Expected: `uv.lock` updates, no errors.

- [x] **Step 3: Verify ruff runs**

```bash
uv run ruff check src/ tests/
```

Expected: either `All checks passed!` or a list of lint errors to fix. Fix any errors before continuing.

- [x] **Step 4: Verify pyright runs**

```bash
uv run pyright src/
```

Expected: either `0 errors, 0 warnings` or type errors. Note any errors — they will be non-blocking in CI (warning-only) so you don't need to fix them now.

Current result: 30 baseline errors remain in `approval`, `evidence`, `sidecar`, and `workflows`; CI keeps pyright non-blocking until a dedicated type-hardening pass.

- [x] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock
git commit -m "chore: add ruff and pyright to dev dependencies"
```

---

## Task 2: Create docker-compose.test.yml

**Files:**
- Create: `docker-compose.test.yml`

The test compose file is a standalone stack — it does NOT extend `docker-compose.yml`. It uses `tmpfs` for Postgres data so the DB is always clean and tears down completely after each run.

- [x] **Step 1: Create docker-compose.test.yml**

```yaml
services:
  test-runner:
    build:
      context: .
    command:
      - uv
      - run
      - pytest
      - tests/
      - -v
      - --tb=short
    environment:
      - DATABASE_URL=postgresql+asyncpg://pod:pod@postgres:5432/pod
      - REDIS_URL=redis://redis:6379/0
      - SQS_QUEUE_URL=http://elasticmq:9324/000000000000/concept_ingest.fifo
      - AWS_REGION=us-east-1
      - AWS_ACCESS_KEY_ID=local
      - AWS_SECRET_ACCESS_KEY=local
      - ANTHROPIC_API_KEY=test-placeholder
      - OPENAI_API_KEY=test-placeholder
      - STORE_ID=test-store
      - INTERNAL_API_TOKEN=test-token
      - APPROVAL_API_URL=http://localhost:8000
      - TEST_MODE=true
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_started
      elasticmq:
        condition: service_started

  postgres:
    image: postgres:16-alpine
    environment:
      - POSTGRES_USER=pod
      - POSTGRES_PASSWORD=pod
      - POSTGRES_DB=pod
    tmpfs:
      - /var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U pod -d pod"]
      interval: 5s
      timeout: 3s
      retries: 20

  redis:
    image: redis:7-alpine

  elasticmq:
    image: softwaremill/elasticmq-native:1.6.12
```

- [ ] **Step 2: Run it locally to verify the stack starts and tests pass**

```bash
docker compose -f docker-compose.test.yml up --abort-on-container-exit --exit-code-from test-runner
```

Expected: All services start, tests run, `test-runner` exits 0.

Current result: pending on this machine because `docker` is unavailable (`zsh:1: command not found: docker`).

If tests fail, fix them before continuing — the CI will gate on this.

- [ ] **Step 3: Tear down the test stack**

```bash
docker compose -f docker-compose.test.yml down -v
```

Expected: All containers removed, no volumes left behind.

- [x] **Step 4: Commit**

```bash
git add docker-compose.test.yml
git commit -m "ci: add ephemeral test compose stack"
```

---

## Task 3: Create CI workflow

**Files:**
- Create: `.github/workflows/ci.yml`

- [x] **Step 1: Create the .github/workflows directory**

```bash
mkdir -p .github/workflows
```

- [x] **Step 2: Create .github/workflows/ci.yml**

```yaml
name: CI

on:
  push:
    branches: ["**"]
  pull_request:
    branches: [main]

jobs:
  ci:
    runs-on: [self-hosted, pod-local]
    timeout-minutes: 10

    steps:
      - uses: actions/checkout@v4

      - name: Install uv
        uses: astral-sh/setup-uv@v3
        with:
          version: "latest"

      - name: Install dependencies
        run: uv sync --frozen --dev

      - name: Lint
        run: uv run ruff check src/ tests/

      - name: Format check
        run: uv run ruff format --check src/ tests/

      - name: Run tests
        run: |
          docker compose -f docker-compose.test.yml up \
            --abort-on-container-exit \
            --exit-code-from test-runner

      - name: Teardown test containers
        if: always()
        run: docker compose -f docker-compose.test.yml down -v

      - name: Type check
        run: uv run pyright src/
        continue-on-error: true
```

- [x] **Step 3: Validate the YAML is well-formed**

```bash
python3 -c "import yaml; yaml.safe_load(open('.github/workflows/ci.yml'))" && echo "YAML valid"
```

Expected: `YAML valid`

Current result: validated with Ruby's YAML parser because PyYAML is not installed in the local Python environment.

- [ ] **Step 4: Commit and push to trigger the workflow**

Current result: committed locally; push is pending.

```bash
git add .github/workflows/ci.yml
git commit -m "ci: add GitHub Actions CI workflow"
git push
```

- [ ] **Step 5: Verify the workflow appears in GitHub**

Go to: `https://github.com/<your-org>/<repo>/actions`

Expected: CI workflow appears and is running (it will queue until the self-hosted runner is registered — that's Task 5).

---

## Task 4: Create deploy workflow

**Files:**
- Create: `.github/workflows/deploy.yml`

- [x] **Step 1: Create .github/workflows/deploy.yml**

```yaml
name: Deploy to M5 Ultra

on:
  workflow_dispatch:
    inputs:
      force_rebuild:
        description: "Force rebuild (bypass Docker layer cache)"
        required: false
        default: "false"
        type: boolean

jobs:
  deploy:
    runs-on: [self-hosted, pod-local]
    timeout-minutes: 30

    steps:
      - uses: actions/checkout@v4

      - name: Write .env
        run: |
          cat > .env << 'ENVEOF'
          ANTHROPIC_API_KEY=${{ secrets.ANTHROPIC_API_KEY }}
          OPENAI_API_KEY=${{ secrets.OPENAI_API_KEY }}
          INTERNAL_API_TOKEN=${{ secrets.INTERNAL_API_TOKEN }}
          STORE_ID=${{ secrets.STORE_ID }}
          TELEGRAM_BOT_TOKEN=${{ secrets.TELEGRAM_BOT_TOKEN }}
          TELEGRAM_CHAT_ID=${{ secrets.TELEGRAM_CHAT_ID }}
          DATABASE_URL=postgresql+asyncpg://pod:pod@postgres:5432/pod
          REDIS_URL=redis://redis:6379/0
          SQS_QUEUE_URL=http://elasticmq:9324/000000000000/concept_ingest.fifo
          AWS_REGION=us-east-1
          AWS_ACCESS_KEY_ID=local
          AWS_SECRET_ACCESS_KEY=local
          ENVEOF

      - name: Build containers
        run: |
          if [ "${{ inputs.force_rebuild }}" = "true" ]; then
            docker compose build --no-cache
          else
            docker compose build
          fi

      - name: Start infra services
        run: docker compose up -d postgres redis elasticmq

      - name: Wait for Postgres to be healthy
        run: |
          for i in $(seq 1 20); do
            docker compose exec -T postgres pg_isready -U pod -d pod && break
            echo "Waiting for postgres... ($i/20)"
            sleep 3
          done

      - name: Run migrations
        run: uv run alembic upgrade head

      - name: Start app services
        run: docker compose up -d

      - name: Health check all services
        run: |
          for port in 8000 8001 8002; do
            echo "Checking :$port/ready..."
            for i in $(seq 1 12); do
              curl -sf http://localhost:$port/ready && echo " :$port OK" && break
              echo "  waiting... ($i/12)"
              sleep 5
            done
          done

      - name: Notify Telegram — success
        if: success()
        run: |
          curl -s -X POST \
            "https://api.telegram.org/bot${{ secrets.TELEGRAM_BOT_TOKEN }}/sendMessage" \
            -d "chat_id=${{ secrets.TELEGRAM_CHAT_ID }}" \
            -d "text=✅ POD deployed — $(git rev-parse --short HEAD)"

      - name: Notify Telegram — failure
        if: failure()
        run: |
          curl -s -X POST \
            "https://api.telegram.org/bot${{ secrets.TELEGRAM_BOT_TOKEN }}/sendMessage" \
            -d "chat_id=${{ secrets.TELEGRAM_CHAT_ID }}" \
            -d "text=❌ POD deploy FAILED — $(git rev-parse --short HEAD) — check GitHub Actions"
```

- [x] **Step 2: Validate the YAML**

```bash
python3 -c "import yaml; yaml.safe_load(open('.github/workflows/deploy.yml'))" && echo "YAML valid"
```

Expected: `YAML valid`

Current result: validated with Ruby's YAML parser because PyYAML is not installed in the local Python environment.

- [ ] **Step 3: Commit and push**

Current result: committed locally; push is pending.

```bash
git add .github/workflows/deploy.yml
git commit -m "ci: add manual deploy workflow with Telegram notifications"
git push
```

- [ ] **Step 4: Verify the workflow appears in GitHub UI**

Go to: `https://github.com/<your-org>/<repo>/actions`

Expected: "Deploy to M5 Ultra" workflow appears in the left sidebar with a "Run workflow" button.

---

## Task 5: Create Makefile for local shortcuts

**Files:**
- Create: `Makefile`

**Prerequisite:** `make deploy` uses the `gh` CLI. Verify it's installed: `gh --version`. If not: `brew install gh && gh auth login`.

- [x] **Step 1: Create Makefile**

```makefile
.PHONY: test lint format typecheck deploy

test:
	docker compose -f docker-compose.test.yml up --abort-on-container-exit --exit-code-from test-runner
	docker compose -f docker-compose.test.yml down -v

lint:
	uv run ruff check src/ tests/

format:
	uv run ruff format src/ tests/

typecheck:
	uv run pyright src/

deploy:
	gh workflow run deploy.yml
```

> **Note:** The indentation in Makefiles MUST be a tab character (`\t`), not spaces. If your editor converts tabs to spaces, the Makefile will silently break. Verify with `cat -A Makefile | head -5` — you should see `^I` before each recipe line.

- [x] **Step 2: Verify tab indentation**

```bash
cat -A Makefile | grep "docker\|uv\|gh"
```

Expected: Each line starts with `^I` (tab character).

Current result: verified with `sed -n l Makefile` because macOS `cat` does not support `-A`.

- [ ] **Step 3: Verify make test runs**

```bash
make test
```

Expected: Same output as running docker compose manually — tests pass, containers tear down.

Current result: pending on this machine because `docker` is unavailable.

- [x] **Step 4: Commit**

```bash
git add Makefile
git commit -m "chore: add Makefile with test/lint/deploy shortcuts"
git push
```

---

## Task 6: Register self-hosted runner on target machine

This task runs on the **target machine** (M5 Ultra, or your dev Mac as a bridge until hardware arrives).

- [ ] **Step 1: Open runner registration in GitHub**

Go to: `https://github.com/<your-org>/<repo>/settings/actions/runners/new`

Select: macOS, ARM64.

Copy the registration token shown — it expires in 1 hour.

- [ ] **Step 2: Download and configure the runner on the target machine**

SSH into (or sit at) the target machine, then run the commands shown in the GitHub UI. They will look like:

```bash
mkdir -p ~/actions-runner && cd ~/actions-runner
curl -o actions-runner-osx-arm64.tar.gz -L https://github.com/actions/runner/releases/download/v<version>/actions-runner-osx-arm64-<version>.tar.gz
tar xzf actions-runner-osx-arm64.tar.gz
./config.sh --url https://github.com/<your-org>/<repo> --token <YOUR_TOKEN>
```

When prompted for runner name: enter `pod-local`
When prompted for labels: enter `pod-local`
When prompted for work folder: accept default (`_work`)

- [ ] **Step 3: Install as a persistent service**

```bash
sudo ./svc.sh install
sudo ./svc.sh start
```

Expected: Runner starts and shows as "Idle" in GitHub → Settings → Actions → Runners.

- [ ] **Step 4: Verify runner picks up the queued CI job**

The CI job from Task 3 (Step 4) should have been queued since Task 3. Now that the runner is registered, it should start and complete.

Go to: `https://github.com/<your-org>/<repo>/actions`

Expected: CI run completes green (or shows real failures to fix).

---

## Task 7: Configure GitHub secrets and branch protection

These are GitHub UI steps — no files to commit.

**Secrets:**

- [ ] **Step 1: Add secrets to the GitHub repo**

Go to: `https://github.com/<your-org>/<repo>/settings/secrets/actions`

Add each secret using the "New repository secret" button:

| Name | Value |
|------|-------|
| `ANTHROPIC_API_KEY` | Your Anthropic key |
| `OPENAI_API_KEY` | Your OpenAI key |
| `INTERNAL_API_TOKEN` | Value from your local `.env` |
| `STORE_ID` | Your Etsy store ID |
| `TELEGRAM_BOT_TOKEN` | Your Telegram bot token |
| `TELEGRAM_CHAT_ID` | Your Telegram chat ID |

**Branch protection:**

- [ ] **Step 2: Enable branch protection on main**

Go to: `https://github.com/<your-org>/<repo>/settings/branches`

Click "Add branch ruleset" (or "Add branch protection rule" on older UI).

Settings to enable:
- Branch name pattern: `main`
- ✅ Require status checks to pass before merging
  - Add required check: `ci` (the job name from `ci.yml`)
- ✅ Require branches to be up to date before merging

Click "Save changes".

- [ ] **Step 3: Verify the deploy workflow works end-to-end**

Go to: `https://github.com/<your-org>/<repo>/actions/workflows/deploy.yml`

Click "Run workflow" → leave `force_rebuild` unchecked → "Run workflow".

Expected:
- All steps complete green
- All three `/ready` endpoints return 200
- Telegram message received: `✅ POD deployed — <short-sha>`
