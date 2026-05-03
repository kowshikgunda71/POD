# CI/CD Pipeline Design — Law-Humor POD Autopilot

**Date**: 2026-05-02  
**Status**: Approved  
**Scope**: GitHub Actions CI + manual deploy workflow targeting M5 Ultra local hardware

---

## 1. Goals

- Tests run automatically on every push — no manual discipline required
- Deploys are one click from the GitHub UI — no SSH, no local scripts
- Pipeline costs $0 — self-hosted runner on M5 Ultra, GitHub free tier for code hosting
- LiteLLM switchover (cloud bridge → local Ollama) requires changing one secret and redeploying — no pipeline changes

---

## 2. Architecture

```
Developer Laptop
    └── git push → GitHub (code + secrets + workflow UI)
                        │
                        ▼
          Self-hosted GitHub Actions Runner
          (installed on M5 Ultra, polls GitHub outbound — no open ports)
                        │
            ┌───────────┴───────────┐
            │                       │
     CI Workflow               Deploy Workflow
   (every push, auto)       (manual workflow_dispatch)
   ruff → pytest → pyright   build → up -d → migrate → healthcheck
```

**Bridge mode (until M5 Ultra arrives)**: runner runs on the dev Mac. On hardware day, unregister the Mac runner, register the M5 Ultra — workflow files unchanged.

---

## 3. Self-Hosted Runner Setup

Install once on the target machine:

1. GitHub → repo → Settings → Actions → Runners → New self-hosted runner
2. Follow the install script (downloads `actions-runner`, registers with a token)
3. Run as a persistent service: `./svc.sh install && ./svc.sh start`
4. Label the runner `pod-local` — workflows target this label explicitly so they never accidentally route to GitHub-hosted compute

Runner working directory: `/opt/pod/actions-runner/`  
Repo clone path: `/opt/pod/app/` (runner checks out fresh on each job)

---

## 4. CI Workflow — `.github/workflows/ci.yml`

**Trigger**: every push to any branch, every pull request to `main`  
**Runner**: `pod-local` (self-hosted)  
**Target time**: under 3 minutes

Steps (fast-fail order):

| Step | Command | Gate |
|------|---------|------|
| Lint | `uv run ruff check src/ tests/` | Hard fail |
| Format check | `uv run ruff format --check src/ tests/` | Hard fail |
| Tests | `docker compose -f docker-compose.test.yml up --abort-on-container-exit` | Hard fail |
| Type check | `uv run pyright src/` | Warning only (non-blocking until tightened) |

Test compose file (`docker-compose.test.yml`) spins up real Postgres, Redis, ElasticMQ — no mocks. Mirrors the production stack exactly. Torn down after each CI run.

**Branch protection on `main`**: CI must pass before any PR can merge.

---

## 5. Deploy Workflow — `.github/workflows/deploy.yml`

**Trigger**: manual `workflow_dispatch` from GitHub UI → Actions tab  
**Runner**: `pod-local` (self-hosted, runs directly on M5 Ultra — no SSH hop)

**Input parameter**: `force_rebuild` (boolean, default: `false`) — bypasses Docker layer cache. Use after `uv.lock` changes or base image bumps.

Steps:

```
1. git pull origin main
2. Write .env from GitHub secrets → /opt/pod/app/.env
3. docker compose build [--no-cache if force_rebuild=true]
4. docker compose up -d postgres redis elasticmq   # infra only
5. uv run alembic upgrade head                     # migrate against healthy postgres
6. docker compose up -d                            # bring up app services
7. Health check: curl http://localhost:8000/ready
                 curl http://localhost:8001/ready
                 curl http://localhost:8002/ready
8. Notify: post deploy summary to Telegram (success or failure)
```

Two-phase startup ensures app containers never see an unmigrated schema — infra comes up first, migrations run, then app services start.

---

## 6. Secrets Management

All secrets stored in **GitHub → Repository Settings → Secrets and Variables → Actions**. Never committed to the repo.

| Secret Name | Used by |
|-------------|---------|
| `ANTHROPIC_API_KEY` | Hermes API, cloud bridge mode |
| `OPENAI_API_KEY` | Hermes fallback |
| `INTERNAL_API_TOKEN` | Service-to-service auth |
| `STORE_ID` | All services |
| `TELEGRAM_BOT_TOKEN` | Deploy notifications |
| `TELEGRAM_CHAT_ID` | Deploy notifications |

The deploy workflow writes these to `/opt/pod/app/.env` on each run so `docker compose` picks them up. This keeps secrets in sync automatically — no manual `.env` editing on the hardware.

---

## 7. LiteLLM Switchover (Cloud Bridge → Local Ollama)

When the M5 Ultra arrives and Ollama is running locally:

1. Add `LITELLM_MODEL=ollama/qwen3` to GitHub secrets (or update existing)
2. Add `OLLAMA_BASE_URL=http://localhost:11434` to GitHub secrets
3. Trigger a manual deploy from the GitHub UI

Nothing else changes. The LiteLLM seam in `config/` is the only mutation point — this is the architecture's key promise from the engineering handoff (§14.2).

---

## 8. File Structure

```
.github/
  workflows/
    ci.yml          ← runs on every push
    deploy.yml      ← manual workflow_dispatch
docker-compose.test.yml  ← test-only stack (no ports exposed, ephemeral volumes)
Makefile            ← optional local shortcuts (make test, make lint)
```

`docker-compose.test.yml` is a thin overlay on `docker-compose.yml` — overrides volumes to use ephemeral mounts and sets `TEST_MODE=true`.

---

## 9. Day-One Checklist (Hardware Arrives)

- [ ] Install self-hosted runner on M5 Ultra, label `pod-local`
- [ ] Unregister dev Mac runner
- [ ] Install Docker, uv, Ollama on M5 Ultra
- [ ] Pull Qwen 3.6-35B-A3B Q4 into Ollama
- [ ] Update `LITELLM_MODEL` secret in GitHub
- [ ] Trigger manual deploy — confirm all 3 `/ready` endpoints return 200
- [ ] Smoke test: create one concept through the full pipeline
