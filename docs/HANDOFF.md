# Law-Humor POD Autopilot — Handoff Document

**Date:** 2026-05-15  
**Author:** Kowshik Gunda  
**Status:** Sprint complete. Hardware arriving ~2026-05-17. No pending code work.

---

## What This Is

Fully-automated Print-on-Demand pipeline for a law-humor Etsy store. Input: concept idea. Output: live Etsy listing with Printify product, Canva design, SEO metadata, policy check, evidence bundle.

All decisions route through a 6-agent Hermes AI layer. Human-in-the-loop via Telegram (Daisy approval). Operator oversight via cockpit API.

Target throughput: ~5 listings/week, fully automated.

---

## Codebase Layout

```
/Users/kowshikgunda/POD/
├── src/pod/
│   ├── agents/          # Hermes agent roles (9 total)
│   ├── approval/        # Approval API + Telegram bot handler
│   ├── concepts/        # Concept candidate store + pgvector similarity
│   ├── contracts/       # Pydantic schemas (listing, product, approval)
│   ├── graph/           # LangGraph 12-state pipeline + nodes
│   ├── operator/        # Cockpit API (7 endpoints) + operator tools
│   ├── policy/          # Hard-fail + review policy engine
│   ├── queue/           # SQS producer + consumer + DLQ logging
│   ├── validators/      # 5 deterministic ProductProfile validators
│   └── workflow/        # Workflow runner API
├── tests/pod/           # 232 tests, all passing
├── migrations/          # Alembic chain 0001 → 0011
├── config/
│   ├── litellm.yaml     # Model aliases (cloud now, GX10 when hardware ready)
│   └── skills/          # Hermes skill files
├── scripts/
│   └── deploy_smoke.sh  # End-to-end smoke script
├── .github/workflows/
│   ├── ci.yml           # Self-hosted runner CI
│   └── deploy.yml       # Manual deploy workflow
└── docker-compose*.yml  # Local stack + test stack
```

**Obsidian vault (living docs):** `/Users/kowshikgunda/Documents/Obsidian Vault/POD/`

---

## Build Status

| Metric | Value |
|--------|-------|
| Tests | 232 passing, 0 failing |
| Pyright | 0 errors |
| Ruff | Clean |
| Last commit | `ea6bf07` — feat: add pgvector, concept loop, product validators, cockpit v0, snooze |

---

## Architecture Overview

### Pipeline (LangGraph 12-state)

```
START
  → research_node      (Hermes: web_researcher role)
  → design_node        (Hermes: worker-design role)
  → seo_node           (Hermes: worker-seo role)
  → policy_node        (deterministic check_policy())
  → approval_node      (Telegram prompt to Daisy)
  ↓  [interrupt_before=publish]
  → [approve] → publish_node   (Printify + Etsy + Canva + evidence bundle)
  → [reject]  → dead-letter
  → [block]   → dead-letter
  → [needs_edits] → owner_edit_node → back to approval_node
  → [snooze]  → defer lifecycle
END
```

### Hermes Agent Layer

9 roles in `src/pod/agents/`:

| Role | Purpose |
|------|---------|
| `orchestrator` | Task routing, multi-turn loop |
| `web_researcher` | Tavily/Exa search, trend research |
| `worker_design` | Canva design generation |
| `worker_seo` | Etsy SEO title/tags/description |
| `worker_evidence` | Evidence bundle assembly |
| `worker_ops` | Queue + approval operations |
| `operator_concierge` | Operator-facing Q&A |
| `security_sentinel` | Self-check + safe healing plans |
| `concept_batch_scorer` | Multi-concept scoring in one invoke() |

Max turns: 5. Audit rows persist to `hermes_audit` table.

### Key Abstractions

- **`ProductProfile`** — Pydantic v2 model: title, description, price, tags, marketplace, design URL, print config
- **5 validators** — SEO (title/tag length), margin (price floor), policy (content check), asset (URL reachable), product config (Printify variant/print area)
- **Cockpit API** — 7 operator endpoints: approvals, recovery, resume-failures, evidence, edit-drafts, concepts, launch-checklist
- **Snooze/defer** — full lifecycle: state, migration 0011, API endpoint, Telegram button, callback

---

## Running Locally

### Prerequisites

- Python 3.12 via `uv`
- Docker (for Postgres + Redis + ElasticMQ + Hermes API)
- `.env` file with credentials (see below)

### Start local stack

```bash
docker-compose up -d
uv run alembic upgrade head
uv run uvicorn pod.approval.api:app --reload --port 8000
```

### Run tests

```bash
uv run pytest tests/ -v
uv run ruff check src/ tests/
uv run pyright src/
```

### Smoke test

```bash
bash scripts/deploy_smoke.sh
```

---

## Credentials Needed

None configured yet. All in `.env` (not committed):

```
DEEPINFRA_API_KEY=
ANTHROPIC_API_KEY=

ETSY_CLIENT_ID=
ETSY_CLIENT_SECRET=
ETSY_SHOP_ID=

PRINTIFY_API_KEY=
PRINTIFY_SHOP_ID=

CANVA_CLIENT_ID=
CANVA_CLIENT_SECRET=

TELEGRAM_BOT_TOKEN=

AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
AWS_REGION=

CLOUDFLARE_R2_ACCOUNT_ID=
CLOUDFLARE_R2_ACCESS_KEY_ID=
CLOUDFLARE_R2_SECRET_ACCESS_KEY=
CLOUDFLARE_R2_BUCKET=

INTERNAL_API_TOKEN=          # shared secret for workflow runner auth
WORKFLOW_RUNNER_TOKEN=
```

---

## Hardware Setup (Pending — ~2026-05-17)

**Device:** ASUS Ascent GX10 (NVIDIA Blackwell GB10 Grace Blackwell Superchip)  
**Memory:** 128 GB LPDDR5X unified  
**AI perf:** ~1 PFLOPS FP4  
**OS:** Linux (CUDA native, Docker native)

### On arrival

```bash
# 1. Install Ollama
curl -fsSL https://ollama.com/install.sh | sh

# 2. Pull worker models (~58 GB total FP4)
ollama pull gemma4:26b        # worker-design
ollama pull qwen3-coder:30b   # worker-seo
ollama pull gemma4            # worker-ops (E4B ~3 GB)
ollama pull deepseek-r1:32b   # worker-evidence

ollama serve

# 3. Switch config/litellm.yaml
#    For each worker role: comment cloud block, uncomment GX10 block
#    api_base: http://ascent-gx10.local:11434/v1

# 4. Register GitHub Actions self-hosted runner
./config.sh --url https://github.com/<org>/<repo> --token <TOKEN> --labels pod-local,blackwell
./run.sh

# 5. Verify
uv run pytest tests/ -v
```

Full instructions: `docs/` → Obsidian `07-Hardware-Notes.md`

---

## Pending Work

### Hardware-gated (do after GX10 setup)

| Task | Notes |
|------|-------|
| Docker CI stack full run | `docker-compose.test.yml` — was blocked (no Docker on dev machine) |
| Self-hosted runner registration | Label: `pod-local,blackwell` |
| Live Ollama model smoke | `uv run pytest tests/pod/hermes/ -v` after model switch |

### Credential-gated (do after `.env` filled)

| Task | Notes |
|------|-------|
| Etsy OAuth activation + draft listing smoke | Need `ETSY_CLIENT_ID/SECRET/SHOP_ID` |
| Printify variant/placeholder configuration | Need `PRINTIFY_API_KEY/SHOP_ID` |
| R2 evidence upload smoke | Need Cloudflare R2 credentials |
| Telegram bot live test | Need `TELEGRAM_BOT_TOKEN` |
| Full end-to-end listing smoke | All credentials + Docker |

### Code (not blocked)

| Task | Notes |
|------|-------|
| Concept learning loop | Daisy feedback → batch scoring → listing candidate picks; inbox + weekly summary |
| Real Hermes tool executors | `pg_query`, `redis_check`, etc. — `register_tool_impl` ready |
| Rollback/recovery runbook | pg_dump, migration downgrade, `publish_recovery_required` playbook |
| Launch observability | Metrics/alerts: queue age, DLQ count, deploys, evidence recovery |

---

## Key Decision Log

Full log in Obsidian `05-Decisions-Log.md`. Key decisions:

- **LangGraph** for pipeline: durable state, `interrupt_before` checkpoint for approval gate
- **Hermes invoke() multi-turn**: real tool dispatch between turns, audit row per call
- **Postgres checkpoint**: approval state in DB, not in-memory — survives restarts
- **FastAPI dependency_overrides** for test DB injection (not `patch()` — async generator deps require override pattern)
- **pgvector cosine similarity** for concept deduplication + similarity search
- **FP4 quantization** on GX10 makes 128 GB ≈ 256 GB BF16 — fits all 4 worker models with 70 GB headroom

---

## Contacts

- **Owner/operator:** Kowshik Gunda — gkowshik95@gmail.com
- **Telegram approval channel:** Daisy (configured via `TELEGRAM_BOT_TOKEN`)

---

## Quick Reference

| Thing | Where |
|-------|-------|
| Architecture | Obsidian `01-Architecture.md` |
| Data contracts | Obsidian `02-Data-Contracts.md` |
| Agent roles/prompts | Obsidian `03-Hermes-Agents.md` |
| External API reference | Obsidian `04-External-APIs.md` |
| Decision log | Obsidian `05-Decisions-Log.md` |
| Build journal | Obsidian `06-Dev-Journal.md` |
| Hardware setup | Obsidian `07-Hardware-Notes.md` |
| Runbooks (6) | Obsidian `08-Runbooks.md` |
| Operator sidecar flows | Obsidian `09-Operator-Sidecar-Flows.md` |
| Obsidian vault | `/Users/kowshikgunda/Documents/Obsidian Vault/POD/` |
| Implementation plan | `docs/superpowers/plans/2026-04-27-law-humor-pod-autopilot.md` |
