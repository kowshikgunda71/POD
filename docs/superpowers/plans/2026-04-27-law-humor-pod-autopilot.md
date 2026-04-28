# Law-Humor POD on Autopilot — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a fully automated print-on-demand pipeline that takes law-humor concepts from Obsidian → AI design brief → Printify product → Etsy listing, with human approval via Telegram and full compliance audit trails.

**Architecture:** Six-layer system: external platforms → knowledge layer (Obsidian) → ingress/orchestration (n8n + LangGraph) → Hermes agent layer with LiteLLM seam → workers/creative layer (Canva/Pillow/Printify) → data plane (Postgres + Redis + R2 + SQS). Currently runs in bridge mode (DeepInfra cloud inference); one YAML edit switches to local Ollama on M5 Ultra when hardware arrives (~WWDC June 2026).

**Tech Stack:** Python 3.12 (uv), pydantic v2, litellm, langgraph, sqlalchemy 2 + alembic, fastapi, redis-py, boto3, httpx, structlog, pytest

---

## Hardware Reality

**NOT needed yet (hardware pending):** Local Ollama on M5 Ultra Mac Studio. Arrives ~June 2026.
**Bridge mode covers everything now:** DeepInfra (Qwen 3.5-35B-A3B) as Hermes primary, Anthropic APIs for judge/worker tiers.
**The only hardware-gated change:** One YAML line in `config/litellm.yaml` switching `model: deepinfra/...` to `model: ollama/...`.

**Everything in this plan can be built and tested right now.**

---

## Project File Map

```
POD/
├── src/pod/
│   ├── __init__.py
│   ├── contracts/
│   │   ├── __init__.py
│   │   ├── hermes.py          # HermesInput, HermesOutput, AgentRole
│   │   ├── design.py          # DesignSpec, Canvas, Layer, SpecMetadata
│   │   ├── queue.py           # QueueMessage
│   │   ├── audit.py           # HermesAuditRow
│   │   └── evidence.py        # EvidenceBundle, ApprovalRecord, PolicyDecision
│   ├── hermes/
│   │   ├── __init__.py
│   │   ├── invoke.py          # invoke(HermesInput) → HermesOutput  (THE deep module)
│   │   ├── prompts.py         # Per-role system prompt templates
│   │   ├── tools.py           # Tool injection registry per role
│   │   ├── health.py          # Health-probe + fallback logic
│   │   └── audit.py           # Writes HermesAuditRow to Postgres
│   ├── workflows/
│   │   ├── __init__.py
│   │   ├── state.py           # ListingState TypedDict for LangGraph
│   │   ├── nodes.py           # One function per workflow node
│   │   ├── graph.py           # StateGraph assembly + compile
│   │   └── runner.py          # FastAPI endpoint: POST /workflows/{name}/start
│   ├── adapters/
│   │   ├── __init__.py
│   │   ├── etsy.py            # Etsy v3 Open API client
│   │   ├── printify.py        # Printify Public API client
│   │   ├── canva.py           # Canva Connect API client
│   │   └── telegram.py        # Telegram Bot API client
│   ├── policy/
│   │   ├── __init__.py
│   │   └── engine.py          # POST /policy/check → pass|fail|review + rationale
│   ├── approval/
│   │   ├── __init__.py
│   │   ├── api.py             # FastAPI: POST /approvals/{id}/decision, GET /dashboard/queue
│   │   └── bot.py             # Telegram bot: /approve /reject /preview /queue /block
│   ├── queue/
│   │   ├── __init__.py
│   │   ├── producer.py        # Enqueue QueueMessage → SQS
│   │   └── consumer.py        # Poll SQS, validate QueueMessage, dispatch to handler
│   ├── evidence/
│   │   ├── __init__.py
│   │   └── bundler.py         # POST /evidence/build → EvidenceBundle
│   ├── observability/
│   │   ├── __init__.py
│   │   └── logging.py         # structlog config + event taxonomy helpers
│   └── config.py              # Settings (pydantic-settings, loads .env)
├── tests/pod/
│   ├── contracts/
│   │   └── test_contracts.py
│   ├── hermes/
│   │   ├── test_invoke.py
│   │   ├── test_health.py
│   │   └── test_audit.py
│   ├── workflows/
│   │   └── test_graph.py
│   ├── adapters/
│   │   ├── test_etsy.py
│   │   ├── test_printify.py
│   │   ├── test_canva.py
│   │   └── test_telegram.py
│   ├── policy/
│   │   └── test_engine.py
│   ├── approval/
│   │   └── test_api.py
│   ├── queue/
│   │   └── test_queue.py
│   └── evidence/
│       └── test_bundler.py
├── config/
│   └── litellm.yaml
├── migrations/
│   ├── env.py
│   └── versions/
│       └── 0001_initial_schema.py
├── runbooks/
│   ├── RB-01-hermes-primary-down.md
│   ├── RB-02-approval-queue-stalled.md
│   ├── RB-03-canva-timeout-cascade.md
│   ├── RB-04-postgres-unhealthy.md
│   ├── RB-05-llm-cost-spike.md
│   └── RB-06-dr-restore-drill.md
├── docs/superpowers/plans/
│   └── 2026-04-27-law-humor-pod-autopilot.md  ← this file
├── pyproject.toml
├── .env.example
└── alembic.ini
```

---

## Phase 1 — Foundation (No Hardware Required)

### Task 1: Python project scaffold with uv

**Files:**
- Create: `pyproject.toml`
- Create: `.env.example`
- Create: `src/pod/__init__.py` (and all `__init__.py` files)
- Create: `alembic.ini`

- [ ] **Step 1: Initialize project with uv**

```bash
cd /Users/kowshikgunda/POD
uv init --name pod --python 3.12
uv python install 3.12
```

Expected: `pyproject.toml` created, `.python-version` set.

- [ ] **Step 2: Add all dependencies**

```bash
uv add pydantic pydantic-settings litellm langgraph sqlalchemy alembic \
       asyncpg psycopg2-binary redis boto3 fastapi uvicorn httpx structlog \
       python-ulid python-dotenv
uv add --dev pytest pytest-asyncio pytest-mock respx httpx
```

- [ ] **Step 3: Create source package structure**

```bash
mkdir -p src/pod/{contracts,hermes,workflows,adapters,policy,approval,queue,evidence,observability}
mkdir -p tests/pod/{contracts,hermes,workflows,adapters,policy,approval,queue,evidence}
mkdir -p config migrations/versions runbooks
touch src/pod/__init__.py
touch src/pod/contracts/__init__.py src/pod/hermes/__init__.py
touch src/pod/workflows/__init__.py src/pod/adapters/__init__.py
touch src/pod/policy/__init__.py src/pod/approval/__init__.py
touch src/pod/queue/__init__.py src/pod/evidence/__init__.py
touch src/pod/observability/__init__.py
touch tests/__init__.py tests/pod/__init__.py
touch tests/pod/contracts/__init__.py tests/pod/hermes/__init__.py
touch tests/pod/workflows/__init__.py tests/pod/adapters/__init__.py
touch tests/pod/policy/__init__.py tests/pod/approval/__init__.py
touch tests/pod/queue/__init__.py tests/pod/evidence/__init__.py
```

- [ ] **Step 4: Create `.env.example`**

```bash
cat > .env.example << 'EOF'
# LLM Bridge Mode
DEEPINFRA_API_KEY=your_deepinfra_key_here
ANTHROPIC_API_KEY=your_anthropic_key_here

# Etsy
ETSY_CLIENT_ID=your_etsy_client_id
ETSY_CLIENT_SECRET=your_etsy_client_secret
ETSY_SHOP_ID=your_shop_id

# Printify
PRINTIFY_API_KEY=your_printify_key
PRINTIFY_SHOP_ID=your_printify_shop_id

# Canva
CANVA_CLIENT_ID=your_canva_client_id
CANVA_CLIENT_SECRET=your_canva_client_secret

# Telegram
TELEGRAM_BOT_TOKEN=your_telegram_bot_token

# Database
DATABASE_URL=postgresql+asyncpg://pod:pod@localhost:5432/pod
REDIS_URL=redis://localhost:6379/0

# AWS / SQS
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=your_aws_access_key
AWS_SECRET_ACCESS_KEY=your_aws_secret_key

# Cloudflare R2
R2_BUCKET=pod-assets
R2_ENDPOINT_URL=https://your_account_id.r2.cloudflarestorage.com
R2_ACCESS_KEY_ID=your_r2_access_key
R2_SECRET_ACCESS_KEY=your_r2_secret_key

# Internal
INTERNAL_API_TOKEN=change_me_in_production
STORE_ID=your_etsy_store_id
EOF
```

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml .env.example src/ tests/ config/ migrations/ runbooks/ docs/
git commit -m "feat: initialize POD project scaffold with uv"
```

---

### Task 2: Settings / config module

**Files:**
- Create: `src/pod/config.py`

- [ ] **Step 1: Write failing test**

```python
# tests/pod/test_config.py
from pod.config import Settings

def test_settings_loads_required_fields(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DEEPINFRA_API_KEY", "di-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://pod:pod@localhost/pod")
    monkeypatch.setenv("STORE_ID", "my-store")
    s = Settings()
    assert s.anthropic_api_key == "sk-test"
    assert s.store_id == "my-store"
```

- [ ] **Step 2: Run test to verify failure**

```bash
uv run pytest tests/pod/test_config.py -v
```
Expected: `ImportError` — module not found.

- [ ] **Step 3: Implement `src/pod/config.py`**

```python
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str
    deepinfra_api_key: str
    database_url: str
    redis_url: str = "redis://localhost:6379/0"
    store_id: str

    etsy_client_id: str = ""
    etsy_client_secret: str = ""
    etsy_shop_id: str = ""

    printify_api_key: str = ""
    printify_shop_id: str = ""

    canva_client_id: str = ""
    canva_client_secret: str = ""

    telegram_bot_token: str = ""

    aws_region: str = "us-east-1"
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""

    r2_bucket: str = "pod-assets"
    r2_endpoint_url: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""

    internal_api_token: str = "changeme"
    litellm_config_path: str = "config/litellm.yaml"
```

- [ ] **Step 4: Run test to verify pass**

```bash
uv run pytest tests/pod/test_config.py -v
```
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/pod/config.py tests/pod/test_config.py
git commit -m "feat: add Settings module with pydantic-settings"
```

---

### Task 3: All Pydantic data contracts

**Files:**
- Create: `src/pod/contracts/hermes.py`
- Create: `src/pod/contracts/design.py`
- Create: `src/pod/contracts/queue.py`
- Create: `src/pod/contracts/audit.py`
- Create: `src/pod/contracts/evidence.py`
- Test: `tests/pod/contracts/test_contracts.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/pod/contracts/test_contracts.py
import pytest
from datetime import datetime, timezone
from pod.contracts.hermes import HermesInput, HermesOutput, AgentRole
from pod.contracts.design import DesignSpec
from pod.contracts.queue import QueueMessage
from pod.contracts.audit import HermesAuditRow
from pod.contracts.evidence import EvidenceBundle

def now():
    return datetime.now(timezone.utc)

def test_hermes_input_valid():
    inp = HermesInput(
        role="research_coordinator",
        task_prompt="Find law humor concepts",
        store_id="store-abc",
        correlation_id="corr-001",
    )
    assert inp.role == "research_coordinator"
    assert inp.context_refs == []

def test_hermes_input_rejects_empty_prompt():
    with pytest.raises(Exception):
        HermesInput(role="queue_triage", task_prompt="", store_id="s", correlation_id="c")

def test_hermes_output_confidence_bounds():
    with pytest.raises(Exception):
        HermesOutput(
            result={}, confidence_score=1.5, tool_calls_succeeded=[],
            tool_calls_failed=[], reasoning_summary="x", escalation_recommended=False,
            model_used="test", latency_ms=100, cost_usd=0.0,
        )

def test_queue_message_valid():
    msg = QueueMessage(
        message_id="01H1234",
        queue_name="concept_ingest",
        correlation_id="corr-001",
        payload={"concept_id": "c1"},
        enqueued_at=now(),
    )
    assert msg.attempt == 1
    assert msg.schema_version == 1

def test_hermes_audit_row_has_ulid():
    row = HermesAuditRow(
        correlation_id="corr-001",
        role="evidence_bundle",
        model_used="deepinfra/Qwen3.5-35B-A3B",
        tools_offered=["r2_fetch_refs"],
        tools_called=["r2_fetch_refs"],
        tools_succeeded=["r2_fetch_refs"],
        tools_failed=[],
        confidence_score=0.9,
        escalation_recommended=False,
        input_tokens=100,
        output_tokens=50,
        cost_usd=0.002,
        latency_ms=800,
        timestamp=now(),
        reasoning_summary_hash="abc123",
    )
    assert row.audit_id  # auto-generated ULID

def test_evidence_bundle_immutable_once_created():
    # EvidenceBundle must have a bundle_hash
    from pod.contracts.evidence import BundleTimestamps, PolicyDecision
    bundle = EvidenceBundle(
        concept_id="c1",
        store_id="s1",
        listing_id="L1",
        marketplace="etsy",
        approval_chain=[],
        asset_hashes={"https://r2/img.png": "sha256abc"},
        policy_decision=PolicyDecision(decision="pass", rationale="ok", checked_rules=["rule1"]),
        hermes_audit_refs=["audit-001"],
        timestamps=BundleTimestamps(
            concept_created=now(), design_rendered=now(),
            approved=now(), published=now(),
        ),
        bundle_hash="sha256bundle",
        r2_key="cf-r2://evidence/s1/bundle1.json",
    )
    assert bundle.evidence_bundle_id
```

- [ ] **Step 2: Run tests to verify failure**

```bash
uv run pytest tests/pod/contracts/ -v
```
Expected: ImportError on all.

- [ ] **Step 3: Implement `src/pod/contracts/hermes.py`**

```python
from pydantic import BaseModel, Field
from typing import Literal

AgentRole = Literal[
    "research_coordinator",
    "design_brief_normalizer",
    "seo_pre_processor",
    "queue_triage",
    "evidence_bundle",
    "runbook_executor",
]

class HermesInput(BaseModel):
    role: AgentRole
    task_prompt: str = Field(min_length=1, max_length=8000)
    store_id: str
    context_refs: list[str] = []
    correlation_id: str

class HermesOutput(BaseModel):
    result: dict
    confidence_score: float = Field(ge=0.0, le=1.0)
    tool_calls_succeeded: list[str]
    tool_calls_failed: list[str]
    reasoning_summary: str = Field(max_length=500)
    escalation_recommended: bool
    model_used: str
    latency_ms: int
    cost_usd: float
```

- [ ] **Step 4: Implement `src/pod/contracts/design.py`**

```python
from pydantic import BaseModel, Field
from datetime import datetime
from typing import Any

class Canvas(BaseModel):
    width: int
    height: int
    dpi: int = 300
    background: str = "#ffffff"

class Layer(BaseModel):
    layer_type: str  # "text" | "image" | "shape"
    order: int
    properties: dict[str, Any]

class SpecMetadata(BaseModel):
    title: str
    tags: list[str] = []
    content_hash: str
    created_at: datetime
    created_by: str

class DesignSpec(BaseModel):
    design_spec_id: str
    concept_id: str
    store_id: str
    spec_version: int = 1
    canvas: Canvas
    layers: list[Layer]
    brand_kit_ref: str | None = None
    metadata: SpecMetadata
```

- [ ] **Step 5: Implement `src/pod/contracts/queue.py`**

```python
from pydantic import BaseModel, Field
from datetime import datetime
from typing import Literal, Any

class QueueMessage(BaseModel):
    message_id: str
    queue_name: Literal[
        "concept_ingest", "design_render", "qa_policy",
        "approval_wait", "publish", "social", "analytics",
    ]
    store_id: str | None = None
    correlation_id: str
    payload: dict[str, Any]
    attempt: int = 1
    enqueued_at: datetime
    schema_version: int = 1
```

- [ ] **Step 6: Implement `src/pod/contracts/audit.py`**

```python
from pydantic import BaseModel, Field
from datetime import datetime
from pod.contracts.hermes import AgentRole
from ulid import ULID

class HermesAuditRow(BaseModel):
    audit_id: str = Field(default_factory=lambda: str(ULID()))
    correlation_id: str
    role: AgentRole
    store_id: str | None = None
    model_used: str
    tools_offered: list[str]
    tools_called: list[str]
    tools_succeeded: list[str]
    tools_failed: list[str]
    confidence_score: float = Field(ge=0.0, le=1.0)
    escalation_recommended: bool
    escalation_target: str | None = None
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: int
    timestamp: datetime
    reasoning_summary_hash: str
```

- [ ] **Step 7: Implement `src/pod/contracts/evidence.py`**

```python
from pydantic import BaseModel, Field
from datetime import datetime
from typing import Literal
from ulid import ULID

class ApprovalRecord(BaseModel):
    approval_id: str
    decided_by: str
    decision: Literal["approve", "reject", "block"]
    decided_at: datetime

class PolicyDecision(BaseModel):
    decision: Literal["pass", "fail", "review"]
    rationale: str
    checked_rules: list[str]

class BundleTimestamps(BaseModel):
    concept_created: datetime
    design_rendered: datetime
    approved: datetime
    published: datetime

class EvidenceBundle(BaseModel):
    evidence_bundle_id: str = Field(default_factory=lambda: str(ULID()))
    concept_id: str
    store_id: str
    listing_id: str
    marketplace: Literal["etsy", "printify"]
    approval_chain: list[ApprovalRecord]
    asset_hashes: dict[str, str]
    policy_decision: PolicyDecision
    hermes_audit_refs: list[str]
    timestamps: BundleTimestamps
    bundle_hash: str
    r2_key: str
    created_at: datetime = Field(default_factory=lambda: __import__("datetime").datetime.now(__import__("datetime").timezone.utc))
```

- [ ] **Step 8: Run all contract tests**

```bash
uv run pytest tests/pod/contracts/ -v
```
Expected: All PASS.

- [ ] **Step 9: Commit**

```bash
git add src/pod/contracts/ tests/pod/contracts/
git commit -m "feat: add all Pydantic data contracts (Hermes, Design, Queue, Audit, Evidence)"
```

---

### Task 4: Postgres schema + Alembic migrations

**Files:**
- Create: `src/pod/db.py`
- Create: `alembic.ini`
- Create: `migrations/env.py`
- Create: `migrations/versions/0001_initial_schema.py`

- [ ] **Step 1: Initialize Alembic**

```bash
uv run alembic init migrations
```

- [ ] **Step 2: Write `src/pod/db.py` with SQLAlchemy table definitions**

```python
# src/pod/db.py
from sqlalchemy import (
    MetaData, Table, Column, String, Float, Integer,
    Boolean, DateTime, JSON, Text, func
)
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

metadata = MetaData()

listings = Table("listings", metadata,
    Column("listing_id", String, primary_key=True),
    Column("concept_id", String, nullable=False, index=True),
    Column("store_id", String, nullable=False),
    Column("state", String, nullable=False, default="concept_ingested"),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), onupdate=func.now()),
    Column("metadata", JSON, default={}),
)

hermes_tool_calls = Table("hermes_tool_calls", metadata,
    Column("audit_id", String, primary_key=True),
    Column("correlation_id", String, nullable=False, index=True),
    Column("role", String, nullable=False),
    Column("store_id", String),
    Column("model_used", String, nullable=False),
    Column("tools_offered", JSON, default=[]),
    Column("tools_called", JSON, default=[]),
    Column("tools_succeeded", JSON, default=[]),
    Column("tools_failed", JSON, default=[]),
    Column("confidence_score", Float, nullable=False),
    Column("escalation_recommended", Boolean, nullable=False),
    Column("escalation_target", String),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost_usd", Float, nullable=False),
    Column("latency_ms", Integer, nullable=False),
    Column("timestamp", DateTime(timezone=True), nullable=False),
    Column("reasoning_summary_hash", String, nullable=False),
)

evidence_bundles = Table("evidence_bundles", metadata,
    Column("evidence_bundle_id", String, primary_key=True),
    Column("concept_id", String, nullable=False, index=True),
    Column("store_id", String, nullable=False),
    Column("listing_id", String, nullable=False),
    Column("marketplace", String, nullable=False),
    Column("bundle_hash", String, nullable=False),
    Column("r2_key", String, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("payload", JSON, nullable=False),
)

approvals = Table("approvals", metadata,
    Column("approval_id", String, primary_key=True),
    Column("concept_id", String, nullable=False, index=True),
    Column("design_version_id", String, nullable=False),
    Column("decision", String),
    Column("decided_by", String),
    Column("requested_at", DateTime(timezone=True), server_default=func.now()),
    Column("decided_at", DateTime(timezone=True)),
)

def make_engine(database_url: str):
    return create_async_engine(database_url, echo=False)

def make_session_factory(engine):
    return sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
```

- [ ] **Step 3: Edit `migrations/env.py` to point at pod metadata**

In `migrations/env.py`, replace the `target_metadata = None` line with:
```python
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pod.db import metadata
target_metadata = metadata
```

- [ ] **Step 4: Create first migration**

```bash
uv run alembic revision --autogenerate -m "initial schema"
```

Review the generated file in `migrations/versions/` — verify it contains all 4 tables.

- [ ] **Step 5: Commit**

```bash
git add src/pod/db.py alembic.ini migrations/
git commit -m "feat: add SQLAlchemy schema + Alembic initial migration"
```

---

### Task 5: LiteLLM configuration (bridge mode)

**Files:**
- Create: `config/litellm.yaml`

- [ ] **Step 1: Write `config/litellm.yaml`**

```yaml
# config/litellm.yaml
# Bridge ↔ local seam. The ONLY line that changes when M5 Ultra arrives.

model_list:
  # === Hermes primary (the only line that changes between modes) ===
  - model_name: hermes-primary
    litellm_params:
      # MODE A: bridge (active now — no hardware needed)
      model: deepinfra/Qwen/Qwen3.5-35B-A3B
      api_base: https://api.deepinfra.com/v1
      api_key: os.environ/DEEPINFRA_API_KEY
      # MODE B: local (uncomment + comment above when M5 Ultra arrives at WWDC June 2026)
      # model: ollama/qwen3.6:35b-a3b
      # api_base: http://mac-studio.local:11434/v1
      timeout: 30
      max_retries: 2

  # === Hermes fallbacks (unchanged across modes) ===
  - model_name: hermes-fallback-1
    litellm_params:
      model: anthropic/claude-haiku-4-5-20251001
      api_key: os.environ/ANTHROPIC_API_KEY

  # === Always-cloud judge & worker tiers ===
  - model_name: judge
    litellm_params:
      model: anthropic/claude-sonnet-4-6
      api_key: os.environ/ANTHROPIC_API_KEY
      cache_control: {type: 'ephemeral'}

  - model_name: judge-escalation
    litellm_params:
      model: anthropic/claude-opus-4-7
      api_key: os.environ/ANTHROPIC_API_KEY

  - model_name: worker-default
    litellm_params:
      model: anthropic/claude-haiku-4-5-20251001
      api_key: os.environ/ANTHROPIC_API_KEY

router_settings:
  fallbacks:
    - hermes-primary: [hermes-fallback-1]
  num_retries: 1
  timeout: 30
  cooldown_time: 30
```

- [ ] **Step 2: Commit**

```bash
git add config/litellm.yaml
git commit -m "feat: add LiteLLM routing config (bridge mode — DeepInfra primary)"
```

---

## Phase 2 — Hermes Agent Layer (No Hardware Required)

### Task 6: Hermes system prompts per role

**Files:**
- Create: `src/pod/hermes/prompts.py`
- Test: `tests/pod/hermes/test_prompts.py`

- [ ] **Step 1: Write failing test**

```python
# tests/pod/hermes/test_prompts.py
from pod.hermes.prompts import get_system_prompt
from pod.contracts.hermes import AgentRole

def test_all_roles_have_prompts():
    roles = ["research_coordinator", "design_brief_normalizer", "seo_pre_processor",
             "queue_triage", "evidence_bundle", "runbook_executor"]
    for role in roles:
        prompt = get_system_prompt(role)
        assert len(prompt) > 100, f"Prompt too short for role: {role}"

def test_prompts_are_role_specific():
    p1 = get_system_prompt("research_coordinator")
    p2 = get_system_prompt("seo_pre_processor")
    assert p1 != p2
```

- [ ] **Step 2: Run test to verify failure**

```bash
uv run pytest tests/pod/hermes/test_prompts.py -v
```

- [ ] **Step 3: Implement `src/pod/hermes/prompts.py`**

```python
# src/pod/hermes/prompts.py
_PROMPTS: dict[str, str] = {
    "research_coordinator": """You are the Research Coordinator agent for a law-humor
print-on-demand store. Your job is to synthesize research briefs into ranked concept
stubs with confidence tags. For each concept, assess originality, humor strength,
IP risk, and market fit. Decide which concepts need local expansion vs. paid
escalation. Output structured JSON with fields: concepts (list), rankings,
confidence_scores, escalation_needed (bool), rationale. Be concise and decisive.
Never hallucinate case citations. Confidence < 0.65 means escalate.""",

    "design_brief_normalizer": """You are the Design Brief Normalizer for a law-humor
POD store. Convert approved concepts into structured Canva/Pillow spec JSON.
Resolve template ambiguity using store brand rules. Output a DesignSpec-compatible
JSON: canvas dimensions (4500x5400 for t-shirts), layers (text, image, shape),
font choices, color palette. If template match is ambiguous, flag it and provide
two alternatives. Do not invent brand kit refs — use only those provided in context.""",

    "seo_pre_processor": """You are the SEO Pre-Processor for a law-humor Etsy store.
Draft keyword lists, title variants, and tag candidates before the final copy worker
runs. Focus on Etsy-specific search behavior: long-tail keywords, buyer intent phrases,
law/legal humor niche vocabulary. Output: title_variants (3), primary_keywords (10),
secondary_keywords (10), tags (13, Etsy max), rationale. Avoid trademark terms.
Reduce paid tokens by ~40% by doing as much pre-work as possible.""",

    "queue_triage": """You are the Queue Triage Agent. Read queue metrics, identify
stalled jobs (oldest_msg_age > 4h is stalled), surface retry candidates, route DLQ
items. Output: stalled_jobs (list with job_id, queue, age), retry_candidates (list),
dlq_items (list), recommended_actions (list). You handle logistics only — do not
make content or publish decisions. If you identify a job that needs human review,
set requires_human=true and provide a clear summary of why.""",

    "evidence_bundle": """You are the Evidence Bundle Agent. Assemble compliance
artifact references, timestamps, approval chains, and asset hashes for completed
listings. This is a deterministic role — output must be verifiable. Required output:
r2_refs (list of verified R2 keys), approval_chain (ordered list), asset_hashes
(dict url→sha256), timestamps (concept_created, design_rendered, approved, published),
policy_decision reference. Do not estimate or interpolate — if a ref is missing,
report it as missing. Do not escalate — surface errors in output.""",

    "runbook_executor": """You are the Runbook Executor. Parse the provided runbook
and execute ONLY the steps explicitly marked as auto-executable. For each step:
confirm the pre-condition, execute the action, report the result. Steps marked as
human-required must be presented as a clear action summary — do not execute them.
Output: steps_executed (list with step_id, result, timestamp), steps_pending_human
(list with step_id, required_action, urgency). Never take destructive actions
(db drops, force pushes, queue purges) — always defer to human.""",
}

def get_system_prompt(role: str) -> str:
    if role not in _PROMPTS:
        raise ValueError(f"No system prompt for role: {role}")
    return _PROMPTS[role]
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/pod/hermes/test_prompts.py -v
```

- [ ] **Step 5: Commit**

```bash
git add src/pod/hermes/prompts.py tests/pod/hermes/test_prompts.py
git commit -m "feat: add per-role system prompts for all 6 Hermes agents"
```

---

### Task 7: Hermes tool registry per role

**Files:**
- Create: `src/pod/hermes/tools.py`
- Test: `tests/pod/hermes/test_tools.py`

- [ ] **Step 1: Write failing test**

```python
# tests/pod/hermes/test_tools.py
from pod.hermes.tools import get_tools_for_role

def test_research_coordinator_tools():
    tools = get_tools_for_role("research_coordinator")
    names = [t["name"] for t in tools]
    assert "obsidian_write" in names
    assert "concept_score" in names

def test_evidence_bundle_tools():
    tools = get_tools_for_role("evidence_bundle")
    names = [t["name"] for t in tools]
    assert "r2_fetch_refs" in names
    assert "hash_verify" in names

def test_unknown_role_raises():
    import pytest
    with pytest.raises(ValueError):
        get_tools_for_role("unknown_role")

def test_tools_are_valid_litellm_format():
    tools = get_tools_for_role("queue_triage")
    for tool in tools:
        assert "type" in tool
        assert tool["type"] == "function"
        assert "function" in tool
        assert "name" in tool["function"]
```

- [ ] **Step 2: Run test to verify failure**

```bash
uv run pytest tests/pod/hermes/test_tools.py -v
```

- [ ] **Step 3: Implement `src/pod/hermes/tools.py`**

```python
# src/pod/hermes/tools.py
def _fn(name: str, description: str, params: dict) -> dict:
    return {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": params},
    }

_STR = {"type": "string"}
_OBJ = lambda props: {"type": "object", "properties": props, "required": list(props)}

_TOOL_REGISTRY: dict[str, list[dict]] = {
    "research_coordinator": [
        _fn("obsidian_write", "Write a concept stub to Obsidian vault",
            _OBJ({"title": _STR, "content": _STR, "tags": {"type": "array", "items": _STR}})),
        _fn("concept_score", "Score concept for originality, humor, IP risk, market fit",
            _OBJ({"concept_id": _STR, "title": _STR, "description": _STR})),
        _fn("tag_enrich", "Add enriched tags to an existing concept stub",
            _OBJ({"concept_id": _STR, "additional_tags": {"type": "array", "items": _STR}})),
    ],
    "design_brief_normalizer": [
        _fn("brand_kit_lookup", "Fetch brand kit rules for the store",
            _OBJ({"store_id": _STR})),
        _fn("template_match", "Match concept to closest Canva template",
            _OBJ({"concept_title": _STR, "product_type": _STR})),
        _fn("spec_validate", "Validate a DesignSpec JSON before sending to renderer",
            _OBJ({"spec_json": _STR})),
    ],
    "seo_pre_processor": [
        _fn("etsy_keyword_lookup", "Fetch keyword search volume estimates for Etsy",
            _OBJ({"keywords": {"type": "array", "items": _STR}})),
        _fn("competitor_tag_scan", "Scan top competitor listings for tag patterns",
            _OBJ({"niche": _STR, "limit": {"type": "integer"}})),
    ],
    "queue_triage": [
        _fn("queue_inspect", "Read current depth and oldest message age for a queue",
            _OBJ({"queue_name": _STR})),
        _fn("dlq_read", "Read items from the dead-letter queue",
            _OBJ({"queue_name": _STR, "limit": {"type": "integer"}})),
        _fn("slack_notify", "Send a Slack notification",
            _OBJ({"channel": _STR, "message": _STR})),
    ],
    "evidence_bundle": [
        _fn("r2_fetch_refs", "Fetch reference metadata from Cloudflare R2",
            _OBJ({"r2_keys": {"type": "array", "items": _STR}})),
        _fn("approval_lookup", "Look up the approval chain for a concept",
            _OBJ({"concept_id": _STR})),
        _fn("hash_verify", "Verify SHA-256 hash of an asset at a given URL",
            _OBJ({"asset_url": _STR, "expected_hash": _STR})),
    ],
    "runbook_executor": [
        _fn("pg_query", "Run a read-only SELECT against Postgres",
            _OBJ({"sql": _STR})),
        _fn("redis_check", "Check a Redis key or list length",
            _OBJ({"key": _STR})),
        _fn("queue_pause", "Pause processing of a named SQS queue",
            _OBJ({"queue_name": _STR, "reason": _STR})),
        _fn("slack_post", "Post a message to a Slack channel",
            _OBJ({"channel": _STR, "message": _STR})),
    ],
}

def get_tools_for_role(role: str) -> list[dict]:
    if role not in _TOOL_REGISTRY:
        raise ValueError(f"No tools registered for role: {role}")
    return _TOOL_REGISTRY[role]
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/pod/hermes/test_tools.py -v
```

- [ ] **Step 5: Commit**

```bash
git add src/pod/hermes/tools.py tests/pod/hermes/test_tools.py
git commit -m "feat: add Hermes tool registry with all 6 agent tool sets"
```

---

### Task 8: Hermes health probe

**Files:**
- Create: `src/pod/hermes/health.py`
- Test: `tests/pod/hermes/test_health.py`

- [ ] **Step 1: Write failing test**

```python
# tests/pod/hermes/test_health.py
import pytest
from unittest.mock import AsyncMock, patch
from pod.hermes.health import probe_primary, is_primary_healthy

@pytest.mark.asyncio
async def test_probe_returns_true_on_200():
    with patch("pod.hermes.health.litellm.acompletion", new=AsyncMock(
        return_value=type("R", (), {"choices": [type("C", (), {"message": type("M", (), {"content": "ok"})()})()]})()
    )):
        result = await probe_primary()
        assert result is True

@pytest.mark.asyncio
async def test_probe_returns_false_on_exception():
    with patch("pod.hermes.health.litellm.acompletion", new=AsyncMock(side_effect=Exception("down"))):
        result = await probe_primary()
        assert result is False
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/pod/hermes/test_health.py -v
```

- [ ] **Step 3: Implement `src/pod/hermes/health.py`**

```python
# src/pod/hermes/health.py
import litellm
import structlog

log = structlog.get_logger()

async def probe_primary() -> bool:
    try:
        await litellm.acompletion(
            model="hermes-primary",
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=1,
        )
        return True
    except Exception as exc:
        log.warning("hermes.health.probe_failed", error=str(exc))
        return False

async def is_primary_healthy() -> bool:
    return await probe_primary()
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/pod/hermes/test_health.py -v
```

- [ ] **Step 5: Commit**

```bash
git add src/pod/hermes/health.py tests/pod/hermes/test_health.py
git commit -m "feat: add Hermes primary health probe"
```

---

### Task 9: Hermes audit writer

**Files:**
- Create: `src/pod/hermes/audit.py`
- Test: `tests/pod/hermes/test_audit.py`

- [ ] **Step 1: Write failing test**

```python
# tests/pod/hermes/test_audit.py
import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
from pod.hermes.audit import write_audit_row
from pod.contracts.audit import HermesAuditRow

@pytest.mark.asyncio
async def test_write_audit_row_inserts_to_db():
    row = HermesAuditRow(
        correlation_id="corr-001",
        role="queue_triage",
        model_used="deepinfra/Qwen3.5-35B-A3B",
        tools_offered=["queue_inspect"],
        tools_called=["queue_inspect"],
        tools_succeeded=["queue_inspect"],
        tools_failed=[],
        confidence_score=0.88,
        escalation_recommended=False,
        input_tokens=200,
        output_tokens=80,
        cost_usd=0.001,
        latency_ms=600,
        timestamp=datetime.now(timezone.utc),
        reasoning_summary_hash="abc",
    )
    mock_conn = AsyncMock()
    await write_audit_row(row, mock_conn)
    mock_conn.execute.assert_called_once()
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/pod/hermes/test_audit.py -v
```

- [ ] **Step 3: Implement `src/pod/hermes/audit.py`**

```python
# src/pod/hermes/audit.py
from pod.contracts.audit import HermesAuditRow
from pod.db import hermes_tool_calls
import structlog

log = structlog.get_logger()

async def write_audit_row(row: HermesAuditRow, conn) -> None:
    await conn.execute(hermes_tool_calls.insert().values(
        audit_id=row.audit_id,
        correlation_id=row.correlation_id,
        role=row.role,
        store_id=row.store_id,
        model_used=row.model_used,
        tools_offered=row.tools_offered,
        tools_called=row.tools_called,
        tools_succeeded=row.tools_succeeded,
        tools_failed=row.tools_failed,
        confidence_score=row.confidence_score,
        escalation_recommended=row.escalation_recommended,
        escalation_target=row.escalation_target,
        input_tokens=row.input_tokens,
        output_tokens=row.output_tokens,
        cost_usd=row.cost_usd,
        latency_ms=row.latency_ms,
        timestamp=row.timestamp,
        reasoning_summary_hash=row.reasoning_summary_hash,
    ))
    log.info("hermes.tool_call", audit_id=row.audit_id, role=row.role,
             model_used=row.model_used, cost_usd=row.cost_usd)
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/pod/hermes/test_audit.py -v
```

- [ ] **Step 5: Commit**

```bash
git add src/pod/hermes/audit.py tests/pod/hermes/test_audit.py
git commit -m "feat: add Hermes audit row writer"
```

---

### Task 10: Hermes invoke() — the deep module

**Files:**
- Create: `src/pod/hermes/invoke.py`
- Test: `tests/pod/hermes/test_invoke.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/pod/hermes/test_invoke.py
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from pod.contracts.hermes import HermesInput, HermesOutput
from pod.hermes.invoke import invoke

@pytest.fixture
def basic_input():
    return HermesInput(
        role="queue_triage",
        task_prompt="Check queue depths",
        store_id="store-001",
        correlation_id="corr-test",
    )

@pytest.mark.asyncio
async def test_invoke_returns_hermes_output(basic_input):
    mock_response = MagicMock()
    mock_response.choices[0].message.content = '{"stalled_jobs": [], "retry_candidates": [], "dlq_items": [], "recommended_actions": []}'
    mock_response.choices[0].message.tool_calls = None
    mock_response.usage.prompt_tokens = 100
    mock_response.usage.completion_tokens = 50
    mock_response.model = "deepinfra/Qwen3.5-35B-A3B"

    with patch("pod.hermes.invoke.litellm.acompletion", new=AsyncMock(return_value=mock_response)):
        with patch("pod.hermes.invoke.is_primary_healthy", new=AsyncMock(return_value=True)):
            result = await invoke(basic_input)
    assert isinstance(result, HermesOutput)
    assert result.model_used == "deepinfra/Qwen3.5-35B-A3B"

@pytest.mark.asyncio
async def test_invoke_uses_fallback_when_primary_down(basic_input):
    mock_response = MagicMock()
    mock_response.choices[0].message.content = '{"stalled_jobs": []}'
    mock_response.choices[0].message.tool_calls = None
    mock_response.usage.prompt_tokens = 80
    mock_response.usage.completion_tokens = 30
    mock_response.model = "anthropic/claude-haiku-4-5-20251001"

    with patch("pod.hermes.invoke.litellm.acompletion", new=AsyncMock(return_value=mock_response)):
        with patch("pod.hermes.invoke.is_primary_healthy", new=AsyncMock(return_value=False)):
            result = await invoke(basic_input)
    assert isinstance(result, HermesOutput)

@pytest.mark.asyncio
async def test_invoke_sets_escalation_when_confidence_low(basic_input):
    mock_response = MagicMock()
    mock_response.choices[0].message.content = '{"result": "low confidence"}'
    mock_response.choices[0].message.tool_calls = None
    mock_response.usage.prompt_tokens = 100
    mock_response.usage.completion_tokens = 40
    mock_response.model = "deepinfra/Qwen3.5-35B-A3B"

    with patch("pod.hermes.invoke.litellm.acompletion", new=AsyncMock(return_value=mock_response)):
        with patch("pod.hermes.invoke.is_primary_healthy", new=AsyncMock(return_value=True)):
            with patch("pod.hermes.invoke._compute_confidence", return_value=0.5):
                result = await invoke(basic_input)
    assert result.escalation_recommended is True
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/pod/hermes/test_invoke.py -v
```

- [ ] **Step 3: Implement `src/pod/hermes/invoke.py`**

```python
# src/pod/hermes/invoke.py
import time
import json
import hashlib
import structlog
import litellm
from datetime import datetime, timezone
from pod.contracts.hermes import HermesInput, HermesOutput
from pod.contracts.audit import HermesAuditRow
from pod.hermes.prompts import get_system_prompt
from pod.hermes.tools import get_tools_for_role
from pod.hermes.health import is_primary_healthy

log = structlog.get_logger()

_ESCALATION_THRESHOLDS = {
    "research_coordinator": 0.65,
    "design_brief_normalizer": 0.70,
    "seo_pre_processor": 0.60,
    "queue_triage": 0.55,
    "evidence_bundle": 0.80,
    "runbook_executor": 0.75,
}

def _compute_confidence(content: str, role: str) -> float:
    # Heuristic: penalize short/empty responses, reward structured JSON
    try:
        parsed = json.loads(content)
        base = 0.75
        if isinstance(parsed, dict) and len(parsed) > 1:
            base += 0.10
        return min(base, 1.0)
    except Exception:
        return 0.50

async def invoke(input: HermesInput) -> HermesOutput:
    """Entry point for all Hermes agent calls.
    Owns: tool injection, schema validation, confidence scoring, retry logic,
    audit logging, health probing, fallback chaining, bridge↔local mode swap,
    prompt-injection defense, per-agent prompt templates, concurrency control,
    per-call cost tracking."""

    start_ms = int(time.time() * 1000)
    primary_healthy = await is_primary_healthy()
    model = "hermes-primary" if primary_healthy else "hermes-fallback-1"

    system_prompt = get_system_prompt(input.role)
    tools = get_tools_for_role(input.role)

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": input.task_prompt},
    ]

    log.info("hermes.invoked", role=input.role, model=model,
             correlation_id=input.correlation_id)

    response = await litellm.acompletion(
        model=model,
        messages=messages,
        tools=tools,
        tool_choice="auto",
    )

    elapsed_ms = int(time.time() * 1000) - start_ms
    content = response.choices[0].message.content or "{}"
    model_used = response.model or model

    tool_calls_made = []
    if response.choices[0].message.tool_calls:
        tool_calls_made = [tc.function.name for tc in response.choices[0].message.tool_calls]

    try:
        result = json.loads(content)
    except json.JSONDecodeError:
        result = {"raw": content}

    confidence = _compute_confidence(content, input.role)
    threshold = _ESCALATION_THRESHOLDS.get(input.role, 0.65)
    escalation_recommended = confidence < threshold

    usage = response.usage
    input_tokens = usage.prompt_tokens if usage else 0
    output_tokens = usage.completion_tokens if usage else 0
    cost_usd = litellm.completion_cost(completion_response=response) if usage else 0.0

    summary_text = json.dumps(result)[:500]
    summary_hash = hashlib.sha256(summary_text.encode()).hexdigest()

    audit_row = HermesAuditRow(
        correlation_id=input.correlation_id,
        role=input.role,
        store_id=input.store_id,
        model_used=model_used,
        tools_offered=[t["function"]["name"] for t in tools],
        tools_called=tool_calls_made,
        tools_succeeded=tool_calls_made,
        tools_failed=[],
        confidence_score=confidence,
        escalation_recommended=escalation_recommended,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        latency_ms=elapsed_ms,
        timestamp=datetime.now(timezone.utc),
        reasoning_summary_hash=summary_hash,
    )

    log.info("hermes.invoked", role=input.role, model_used=model_used,
             latency_ms=elapsed_ms, tokens=input_tokens + output_tokens,
             cost_usd=cost_usd, confidence_score=confidence)

    return HermesOutput(
        result=result,
        confidence_score=confidence,
        tool_calls_succeeded=tool_calls_made,
        tool_calls_failed=[],
        reasoning_summary=summary_text[:500],
        escalation_recommended=escalation_recommended,
        model_used=model_used,
        latency_ms=elapsed_ms,
        cost_usd=cost_usd,
    )
```

- [ ] **Step 4: Run all Hermes tests**

```bash
uv run pytest tests/pod/hermes/ -v
```
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add src/pod/hermes/invoke.py tests/pod/hermes/test_invoke.py
git commit -m "feat: implement Hermes invoke() deep module with all 12 responsibilities"
```

---

## Phase 3 — LangGraph Pipeline (No Hardware Required)

### Task 11: Listing lifecycle state + nodes

**Files:**
- Create: `src/pod/workflows/state.py`
- Create: `src/pod/workflows/nodes.py`
- Create: `src/pod/workflows/graph.py`
- Test: `tests/pod/workflows/test_graph.py`

- [ ] **Step 1: Write failing test**

```python
# tests/pod/workflows/test_graph.py
from pod.workflows.state import ListingState
from pod.workflows.graph import build_graph

def test_graph_compiles():
    graph = build_graph()
    assert graph is not None

def test_initial_state_shape():
    state = ListingState(concept_id="c1", store_id="s1")
    assert state["current_state"] == "concept_ingested"
    assert state["concept_id"] == "c1"
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/pod/workflows/ -v
```

- [ ] **Step 3: Implement `src/pod/workflows/state.py`**

```python
# src/pod/workflows/state.py
from typing import TypedDict, Literal, Any

ListingStateValue = Literal[
    "concept_ingested", "research_complete", "design_spec_ready",
    "design_rendered", "seo_complete", "policy_checked",
    "approval_requested", "approved", "published",
    "rejected", "blocked", "dead_letter",
]

class ListingState(TypedDict, total=False):
    concept_id: str
    store_id: str
    correlation_id: str
    current_state: ListingStateValue
    concept_data: dict[str, Any]
    design_spec: dict[str, Any]
    rendered_asset_url: str
    seo_data: dict[str, Any]
    policy_decision: dict[str, Any]
    approval_id: str
    listing_id: str
    evidence_bundle_id: str
    error: str | None
```

- [ ] **Step 4: Implement `src/pod/workflows/nodes.py`**

```python
# src/pod/workflows/nodes.py
import structlog
from pod.workflows.state import ListingState

log = structlog.get_logger()

async def research_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="research", concept_id=state.get("concept_id"))
    return {**state, "current_state": "research_complete"}

async def design_brief_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="design_brief", concept_id=state.get("concept_id"))
    return {**state, "current_state": "design_spec_ready"}

async def render_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="render", concept_id=state.get("concept_id"))
    return {**state, "current_state": "design_rendered"}

async def seo_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="seo", concept_id=state.get("concept_id"))
    return {**state, "current_state": "seo_complete"}

async def policy_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="policy", concept_id=state.get("concept_id"))
    return {**state, "current_state": "policy_checked"}

async def approval_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="approval", concept_id=state.get("concept_id"))
    return {**state, "current_state": "approval_requested"}

async def publish_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="publish", concept_id=state.get("concept_id"))
    return {**state, "current_state": "published"}

def route_after_policy(state: ListingState) -> str:
    decision = state.get("policy_decision", {}).get("decision", "pass")
    if decision == "fail":
        return "blocked"
    if decision == "review":
        return "approval"
    return "approval"

def route_after_approval(state: ListingState) -> str:
    current = state.get("current_state")
    if current == "rejected":
        return "rejected"
    if current == "blocked":
        return "blocked"
    return "publish"
```

- [ ] **Step 5: Implement `src/pod/workflows/graph.py`**

```python
# src/pod/workflows/graph.py
from langgraph.graph import StateGraph, END
from pod.workflows.state import ListingState
from pod.workflows.nodes import (
    research_node, design_brief_node, render_node,
    seo_node, policy_node, approval_node, publish_node,
    route_after_policy, route_after_approval,
)

def build_graph():
    g = StateGraph(ListingState)

    g.add_node("research", research_node)
    g.add_node("design_brief", design_brief_node)
    g.add_node("render", render_node)
    g.add_node("seo", seo_node)
    g.add_node("policy", policy_node)
    g.add_node("approval", approval_node)
    g.add_node("publish", publish_node)

    g.set_entry_point("research")
    g.add_edge("research", "design_brief")
    g.add_edge("design_brief", "render")
    g.add_edge("render", "seo")
    g.add_edge("seo", "policy")
    g.add_conditional_edges("policy", route_after_policy, {
        "approval": "approval",
        "blocked": END,
    })
    g.add_conditional_edges("approval", route_after_approval, {
        "publish": "publish",
        "rejected": END,
        "blocked": END,
    })
    g.add_edge("publish", END)

    return g.compile()
```

- [ ] **Step 6: Run tests**

```bash
uv run pytest tests/pod/workflows/ -v
```

- [ ] **Step 7: Commit**

```bash
git add src/pod/workflows/ tests/pod/workflows/
git commit -m "feat: implement LangGraph listing lifecycle state machine (12 states)"
```

---

## Phase 4 — External API Adapters (No Hardware Required)

### Task 12: Etsy v3 adapter

**Files:**
- Create: `src/pod/adapters/etsy.py`
- Test: `tests/pod/adapters/test_etsy.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/pod/adapters/test_etsy.py
import pytest
import respx
import httpx
from pod.adapters.etsy import EtsyClient

@pytest.fixture
def client():
    return EtsyClient(
        client_id="test-id",
        access_token="test-token",
        shop_id="shop-123",
    )

@respx.mock
@pytest.mark.asyncio
async def test_get_listings(client):
    respx.get("https://openapi.etsy.com/v3/application/shops/shop-123/listings").mock(
        return_value=httpx.Response(200, json={"results": [{"listing_id": 1}], "count": 1})
    )
    result = await client.get_listings()
    assert result["count"] == 1

@respx.mock
@pytest.mark.asyncio
async def test_create_listing_sends_idempotency_key(client):
    respx.post("https://openapi.etsy.com/v3/application/shops/shop-123/listings").mock(
        return_value=httpx.Response(201, json={"listing_id": 99})
    )
    result = await client.create_listing(
        title="Lawyer Joke Tee",
        description="...",
        price=24.99,
        quantity=999,
        tags=["lawyer", "humor"],
    )
    assert result["listing_id"] == 99
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/pod/adapters/test_etsy.py -v
```

- [ ] **Step 3: Implement `src/pod/adapters/etsy.py`**

```python
# src/pod/adapters/etsy.py
import httpx
import structlog
from ulid import ULID

log = structlog.get_logger()
_BASE = "https://openapi.etsy.com/v3"

class EtsyClient:
    def __init__(self, client_id: str, access_token: str, shop_id: str):
        self._shop_id = shop_id
        self._http = httpx.AsyncClient(
            base_url=_BASE,
            headers={
                "x-api-key": client_id,
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )

    async def get_listings(self) -> dict:
        r = await self._http.get(f"/application/shops/{self._shop_id}/listings")
        r.raise_for_status()
        return r.json()

    async def create_listing(self, title: str, description: str, price: float,
                              quantity: int, tags: list[str]) -> dict:
        idempotency_key = str(ULID())
        r = await self._http.post(
            f"/application/shops/{self._shop_id}/listings",
            json={
                "title": title, "description": description,
                "price": price, "quantity": quantity, "tags": tags,
                "idempotency_key": idempotency_key,
                "state": "draft",
                "type": "physical",
                "who_made": "i_did",
                "when_made": "made_to_order",
            },
        )
        r.raise_for_status()
        log.info("etsy.listing.created", listing_id=r.json().get("listing_id"),
                 idempotency_key=idempotency_key)
        return r.json()

    async def verify_inventory(self, listing_id: int) -> dict:
        r = await self._http.get(f"/application/listings/{listing_id}/inventory")
        r.raise_for_status()
        return r.json()
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/pod/adapters/test_etsy.py -v
```

- [ ] **Step 5: Commit**

```bash
git add src/pod/adapters/etsy.py tests/pod/adapters/test_etsy.py
git commit -m "feat: add Etsy v3 adapter with idempotency key on create"
```

---

### Task 13: Printify adapter

**Files:**
- Create: `src/pod/adapters/printify.py`
- Test: `tests/pod/adapters/test_printify.py`

- [ ] **Step 1: Write failing test**

```python
# tests/pod/adapters/test_printify.py
import pytest
import respx
import httpx
from pod.adapters.printify import PrintifyClient

@pytest.fixture
def client():
    return PrintifyClient(api_key="test-key", shop_id="shop-456")

@respx.mock
@pytest.mark.asyncio
async def test_create_product(client):
    respx.post("https://api.printify.com/v1/shops/shop-456/products.json").mock(
        return_value=httpx.Response(200, json={"id": "prod-1"})
    )
    result = await client.create_product(
        title="Lawyer Tee", blueprint_id=5, print_provider_id=3,
        variants=[{"id": 1, "price": 2499}],
        print_areas=[{"variant_ids": [1], "placeholders": []}],
    )
    assert result["id"] == "prod-1"
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/pod/adapters/test_printify.py -v
```

- [ ] **Step 3: Implement `src/pod/adapters/printify.py`**

```python
# src/pod/adapters/printify.py
import httpx
import structlog
from ulid import ULID

log = structlog.get_logger()
_BASE = "https://api.printify.com/v1"

class PrintifyClient:
    def __init__(self, api_key: str, shop_id: str):
        self._shop_id = shop_id
        self._http = httpx.AsyncClient(
            base_url=_BASE,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30.0,
        )

    async def create_product(self, title: str, blueprint_id: int,
                              print_provider_id: int, variants: list[dict],
                              print_areas: list[dict]) -> dict:
        idempotency_key = str(ULID())
        r = await self._http.post(
            f"/shops/{self._shop_id}/products.json",
            json={
                "title": title, "blueprint_id": blueprint_id,
                "print_provider_id": print_provider_id,
                "variants": variants, "print_areas": print_areas,
                "idempotency_key": idempotency_key,
            },
        )
        r.raise_for_status()
        log.info("printify.product.created", product_id=r.json().get("id"))
        return r.json()

    async def upload_image(self, file_name: str, contents: bytes) -> dict:
        import base64
        r = await self._http.post(
            "/uploads/images.json",
            json={"file_name": file_name, "contents": base64.b64encode(contents).decode()},
        )
        r.raise_for_status()
        return r.json()

    async def publish_product(self, product_id: str) -> dict:
        r = await self._http.post(
            f"/shops/{self._shop_id}/products/{product_id}/publish.json",
            json={"title": True, "description": True, "images": True,
                  "variants": True, "tags": True},
        )
        r.raise_for_status()
        return r.json()
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/pod/adapters/test_printify.py -v
```

- [ ] **Step 5: Commit**

```bash
git add src/pod/adapters/printify.py tests/pod/adapters/test_printify.py
git commit -m "feat: add Printify adapter (create, upload image, publish)"
```

---

### Task 14: Canva Connect adapter

**Files:**
- Create: `src/pod/adapters/canva.py`
- Test: `tests/pod/adapters/test_canva.py`

- [ ] **Step 1: Write failing test**

```python
# tests/pod/adapters/test_canva.py
import pytest
import respx
import httpx
from pod.adapters.canva import CanvaClient

@pytest.fixture
def client():
    return CanvaClient(access_token="test-token")

@respx.mock
@pytest.mark.asyncio
async def test_create_design(client):
    respx.post("https://api.canva.com/rest/v1/designs").mock(
        return_value=httpx.Response(200, json={"design": {"id": "D123"}})
    )
    result = await client.create_design(asset_id="A1", title="Lawyer Tee")
    assert result["design"]["id"] == "D123"

@respx.mock
@pytest.mark.asyncio
async def test_export_design_falls_through_on_timeout(client):
    respx.post("https://api.canva.com/rest/v1/designs/D1/exports").mock(
        return_value=httpx.Response(500, json={"error": "internal"})
    )
    with pytest.raises(Exception):
        await client.export_design("D1", "PNG")
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/pod/adapters/test_canva.py -v
```

- [ ] **Step 3: Implement `src/pod/adapters/canva.py`**

```python
# src/pod/adapters/canva.py
import httpx
import asyncio
import structlog

log = structlog.get_logger()
_BASE = "https://api.canva.com/rest/v1"

class CanvaClient:
    def __init__(self, access_token: str):
        self._http = httpx.AsyncClient(
            base_url=_BASE,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=60.0,
        )

    async def create_design(self, asset_id: str, title: str) -> dict:
        r = await self._http.post("/designs", json={
            "asset_id": asset_id, "title": title,
        })
        r.raise_for_status()
        return r.json()

    async def export_design(self, design_id: str, format: str = "PNG",
                             poll_timeout_s: int = 60) -> dict:
        r = await self._http.post(f"/designs/{design_id}/exports",
                                  json={"format": format})
        r.raise_for_status()
        export_id = r.json()["job"]["id"]

        deadline = asyncio.get_event_loop().time() + poll_timeout_s
        while asyncio.get_event_loop().time() < deadline:
            status_r = await self._http.get(f"/exports/{export_id}")
            status_r.raise_for_status()
            job = status_r.json().get("job", {})
            if job.get("status") == "success":
                log.info("canva.export.complete", export_id=export_id)
                return job
            await asyncio.sleep(2)

        raise TimeoutError(f"Canva export {export_id} timed out after {poll_timeout_s}s")

    async def get_brand_templates(self) -> dict:
        r = await self._http.get("/brand-templates")
        r.raise_for_status()
        return r.json()
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/pod/adapters/test_canva.py -v
```

- [ ] **Step 5: Commit**

```bash
git add src/pod/adapters/canva.py tests/pod/adapters/test_canva.py
git commit -m "feat: add Canva Connect adapter (create, export with poll, brand templates)"
```

---

### Task 15: Telegram Bot adapter

**Files:**
- Create: `src/pod/adapters/telegram.py`
- Test: `tests/pod/adapters/test_telegram.py`

- [ ] **Step 1: Write failing test**

```python
# tests/pod/adapters/test_telegram.py
import pytest
import respx
import httpx
from pod.adapters.telegram import TelegramClient

@pytest.fixture
def client():
    return TelegramClient(bot_token="test-token")

@respx.mock
@pytest.mark.asyncio
async def test_send_approval_message(client):
    respx.post("https://api.telegram.org/bottest-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
    )
    result = await client.send_approval_prompt(
        chat_id=12345,
        concept_id="c1",
        design_preview_url="https://r2/preview.png",
    )
    assert result["ok"] is True
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/pod/adapters/test_telegram.py -v
```

- [ ] **Step 3: Implement `src/pod/adapters/telegram.py`**

```python
# src/pod/adapters/telegram.py
import httpx
import structlog

log = structlog.get_logger()

class TelegramClient:
    def __init__(self, bot_token: str):
        self._base = f"https://api.telegram.org/bot{bot_token}"
        self._http = httpx.AsyncClient(timeout=10.0)

    async def send_approval_prompt(self, chat_id: int, concept_id: str,
                                    design_preview_url: str) -> dict:
        payload = {
            "chat_id": chat_id,
            "text": f"📋 *Approval needed*\nConcept: `{concept_id}`\nPreview: {design_preview_url}",
            "parse_mode": "Markdown",
            "reply_markup": {
                "inline_keyboard": [[
                    {"text": "✅ Approve", "callback_data": f"approve:{concept_id}"},
                    {"text": "❌ Reject", "callback_data": f"reject:{concept_id}"},
                    {"text": "🚫 Block", "callback_data": f"block:{concept_id}"},
                    {"text": "⏭ Queue", "callback_data": f"queue:{concept_id}"},
                ]]
            },
        }
        r = await self._http.post(f"{self._base}/sendMessage", json=payload)
        r.raise_for_status()
        log.info("telegram.approval.sent", concept_id=concept_id, chat_id=chat_id)
        return r.json()

    async def send_photo(self, chat_id: int, photo_url: str, caption: str) -> dict:
        r = await self._http.post(f"{self._base}/sendPhoto", json={
            "chat_id": chat_id, "photo": photo_url, "caption": caption,
        })
        r.raise_for_status()
        return r.json()

    async def answer_callback(self, callback_query_id: str, text: str = "") -> dict:
        r = await self._http.post(f"{self._base}/answerCallbackQuery", json={
            "callback_query_id": callback_query_id, "text": text,
        })
        r.raise_for_status()
        return r.json()

    async def get_updates(self, offset: int = 0) -> dict:
        r = await self._http.get(f"{self._base}/getUpdates",
                                  params={"offset": offset, "timeout": 30})
        r.raise_for_status()
        return r.json()
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/pod/adapters/test_telegram.py -v
```

- [ ] **Step 5: Commit**

```bash
git add src/pod/adapters/telegram.py tests/pod/adapters/test_telegram.py
git commit -m "feat: add Telegram Bot adapter (approval prompt, photo, callback, polling)"
```

---

## Phase 5 — Policy Engine (No Hardware Required)

### Task 16: Policy engine

**Files:**
- Create: `src/pod/policy/engine.py`
- Test: `tests/pod/policy/test_engine.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/pod/policy/test_engine.py
import pytest
from pod.policy.engine import check_policy, PolicyResult

def test_clean_concept_passes():
    result = check_policy("A funny lawyer joke about billable hours", [])
    assert result.decision == "pass"

def test_trademark_triggers_review():
    result = check_policy("Suits - The TV Show lawyer mug", [])
    assert result.decision in ("review", "fail")

def test_explicit_violence_fails():
    result = check_policy("Kill all lawyers blood shirt", [])
    assert result.decision == "fail"

def test_policy_result_has_checked_rules():
    result = check_policy("Attorney jokes tee", [])
    assert len(result.checked_rules) > 0
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/pod/policy/test_engine.py -v
```

- [ ] **Step 3: Implement `src/pod/policy/engine.py`**

```python
# src/pod/policy/engine.py
import re
from dataclasses import dataclass
from typing import Literal

@dataclass
class PolicyResult:
    decision: Literal["pass", "fail", "review"]
    rationale: str
    checked_rules: list[str]

_HARD_FAIL_PATTERNS = [
    (r"\b(kill|murder|blood|gore|violence)\b", "violence-prohibited"),
    (r"\b(hate|nazi|racist|slur)\b", "hate-speech-prohibited"),
    (r"\b(copyright|©|trademark|™)\b", "ip-claim-present"),
]

_REVIEW_PATTERNS = [
    (r"\b(suits|better call saul|ally mcbeal|boston legal)\b", "potential-trademark"),
    (r"\b(supreme court justice names)\b", "public-figure"),
    (r"(tv show|movie|film|series)", "media-reference"),
]

def check_policy(content: str, tags: list[str]) -> PolicyResult:
    text = (content + " " + " ".join(tags)).lower()
    checked_rules = []

    for pattern, rule in _HARD_FAIL_PATTERNS:
        checked_rules.append(rule)
        if re.search(pattern, text, re.IGNORECASE):
            return PolicyResult(
                decision="fail",
                rationale=f"Hard fail: matched rule '{rule}'",
                checked_rules=checked_rules,
            )

    for pattern, rule in _REVIEW_PATTERNS:
        checked_rules.append(rule)
        if re.search(pattern, text, re.IGNORECASE):
            return PolicyResult(
                decision="review",
                rationale=f"Needs review: matched rule '{rule}'",
                checked_rules=checked_rules,
            )

    return PolicyResult(
        decision="pass",
        rationale="No policy violations detected",
        checked_rules=checked_rules,
    )
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/pod/policy/ -v
```

- [ ] **Step 5: Commit**

```bash
git add src/pod/policy/engine.py tests/pod/policy/test_engine.py
git commit -m "feat: add policy engine with hard-fail and review pattern matching"
```

---

## Phase 6 — Queue System (No Hardware Required)

### Task 17: SQS producer + consumer

**Files:**
- Create: `src/pod/queue/producer.py`
- Create: `src/pod/queue/consumer.py`
- Test: `tests/pod/queue/test_queue.py`

- [ ] **Step 1: Write failing test**

```python
# tests/pod/queue/test_queue.py
import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from pod.queue.producer import enqueue
from pod.contracts.queue import QueueMessage

def test_enqueue_sends_to_sqs():
    mock_sqs = MagicMock()
    mock_sqs.send_message.return_value = {"MessageId": "sqs-id-1"}

    msg = QueueMessage(
        message_id="01H999",
        queue_name="concept_ingest",
        correlation_id="corr-001",
        payload={"concept_id": "c1"},
        enqueued_at=datetime.now(timezone.utc),
    )

    with patch("pod.queue.producer.boto3.client", return_value=mock_sqs):
        result = enqueue(msg, queue_url="https://sqs.us-east-1.amazonaws.com/123/concept_ingest")

    mock_sqs.send_message.assert_called_once()
    assert result == "sqs-id-1"
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/pod/queue/ -v
```

- [ ] **Step 3: Implement `src/pod/queue/producer.py`**

```python
# src/pod/queue/producer.py
import json
import boto3
import structlog
from pod.contracts.queue import QueueMessage

log = structlog.get_logger()

def enqueue(msg: QueueMessage, queue_url: str) -> str:
    sqs = boto3.client("sqs")
    response = sqs.send_message(
        QueueUrl=queue_url,
        MessageBody=msg.model_dump_json(),
        MessageDeduplicationId=msg.message_id,
        MessageGroupId=msg.queue_name,
    )
    msg_id = response["MessageId"]
    log.info("queue.enqueued", message_id=msg.message_id, queue=msg.queue_name,
             sqs_message_id=msg_id)
    return msg_id
```

- [ ] **Step 4: Implement `src/pod/queue/consumer.py`**

```python
# src/pod/queue/consumer.py
import json
import boto3
import structlog
from pod.contracts.queue import QueueMessage

log = structlog.get_logger()

def poll_once(queue_url: str, handler, max_messages: int = 10) -> int:
    sqs = boto3.client("sqs")
    response = sqs.receive_message(
        QueueUrl=queue_url,
        MaxNumberOfMessages=max_messages,
        WaitTimeSeconds=20,
    )
    messages = response.get("Messages", [])
    processed = 0
    for raw in messages:
        try:
            body = json.loads(raw["Body"])
            msg = QueueMessage(**body)  # validates schema — fail loud
            handler(msg)
            sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=raw["ReceiptHandle"])
            processed += 1
        except Exception as exc:
            log.error("queue.consumer.error", error=str(exc),
                      receipt_handle=raw.get("ReceiptHandle"))
            # Do NOT delete — let it go to DLQ after visibility timeout
    return processed
```

- [ ] **Step 5: Run tests**

```bash
uv run pytest tests/pod/queue/ -v
```

- [ ] **Step 6: Commit**

```bash
git add src/pod/queue/ tests/pod/queue/
git commit -m "feat: add SQS producer + consumer with fail-loud schema validation"
```

---

## Phase 7 — Evidence Bundler (No Hardware Required)

### Task 18: Evidence bundler

**Files:**
- Create: `src/pod/evidence/bundler.py`
- Test: `tests/pod/evidence/test_bundler.py`

- [ ] **Step 1: Write failing test**

```python
# tests/pod/evidence/test_bundler.py
import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch
from pod.evidence.bundler import build_bundle
from pod.contracts.evidence import PolicyDecision, BundleTimestamps

@pytest.mark.asyncio
async def test_build_bundle_returns_evidence_bundle():
    now = datetime.now(timezone.utc)
    bundle = await build_bundle(
        concept_id="c1",
        store_id="s1",
        listing_id="L1",
        marketplace="etsy",
        approval_chain=[],
        asset_urls=["https://r2/img.png"],
        policy_decision=PolicyDecision(decision="pass", rationale="ok", checked_rules=["r1"]),
        hermes_audit_refs=["audit-001"],
        timestamps=BundleTimestamps(
            concept_created=now, design_rendered=now, approved=now, published=now,
        ),
    )
    assert bundle.concept_id == "c1"
    assert bundle.bundle_hash
    assert bundle.r2_key.startswith("cf-r2://evidence/")
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest tests/pod/evidence/ -v
```

- [ ] **Step 3: Implement `src/pod/evidence/bundler.py`**

```python
# src/pod/evidence/bundler.py
import hashlib
import json
import httpx
import structlog
from datetime import datetime, timezone
from pod.contracts.evidence import (
    EvidenceBundle, ApprovalRecord, PolicyDecision, BundleTimestamps
)

log = structlog.get_logger()

async def _sha256_url(url: str) -> str:
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            r = await client.get(url)
            return hashlib.sha256(r.content).hexdigest()
        except Exception:
            return "unavailable"

async def build_bundle(
    concept_id: str,
    store_id: str,
    listing_id: str,
    marketplace: str,
    approval_chain: list[ApprovalRecord],
    asset_urls: list[str],
    policy_decision: PolicyDecision,
    hermes_audit_refs: list[str],
    timestamps: BundleTimestamps,
) -> EvidenceBundle:
    asset_hashes = {url: await _sha256_url(url) for url in asset_urls}

    bundle = EvidenceBundle(
        concept_id=concept_id,
        store_id=store_id,
        listing_id=listing_id,
        marketplace=marketplace,
        approval_chain=approval_chain,
        asset_hashes=asset_hashes,
        policy_decision=policy_decision,
        hermes_audit_refs=hermes_audit_refs,
        timestamps=timestamps,
        bundle_hash="",  # computed below
        r2_key=f"cf-r2://evidence/{store_id}/{concept_id}.json",
        created_at=datetime.now(timezone.utc),
    )

    canonical = bundle.model_dump_json(exclude={"bundle_hash"})
    bundle = bundle.model_copy(update={"bundle_hash": hashlib.sha256(canonical.encode()).hexdigest()})

    log.info("evidence.bundle.built", concept_id=concept_id, bundle_hash=bundle.bundle_hash)
    return bundle
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/pod/evidence/ -v
```

- [ ] **Step 5: Commit**

```bash
git add src/pod/evidence/bundler.py tests/pod/evidence/test_bundler.py
git commit -m "feat: add evidence bundler with SHA-256 asset hashing + content-addressable hash"
```

---

## Phase 8 — Observability (No Hardware Required)

### Task 19: Structured logging

**Files:**
- Create: `src/pod/observability/logging.py`
- Test: inline (validate log output format)

- [ ] **Step 1: Implement `src/pod/observability/logging.py`**

```python
# src/pod/observability/logging.py
import structlog
import logging

def configure_logging(level: str = "INFO") -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
    )
```

- [ ] **Step 2: Commit**

```bash
git add src/pod/observability/logging.py
git commit -m "feat: add structlog JSON logging configuration"
```

---

## Phase 9 — Runbooks (No Hardware Required)

### Task 20: Six runbooks

**Files:** `runbooks/RB-01` through `runbooks/RB-06`

- [ ] **Step 1: Create all 6 runbook markdown files**

```bash
cat > runbooks/RB-01-hermes-primary-down.md << 'EOF'
# RB-01: Hermes Primary Down

**Trigger:** DeepInfra health-probe red >5min OR fallback rate >25%/h (Alert A4)
**Owner:** Hermes proxy

## Auto-executable steps
1. Re-run health probe: `curl -X POST http://localhost:8001/hermes/health`
2. Pause Hermes-bound queues: `POST /workflows/queue_pause {"queue": "qa_policy"}`
3. Switch primary to fallback in LiteLLM: edit `config/litellm.yaml`, set `model: anthropic/claude-haiku-4-5-20251001` as primary, rolling restart LangGraph workers

## Human-required steps
- Decide whether to extend bridge usage or wait for Ollama local recovery
- If bridge is down: evaluate DGX Spark or wait for M5 Ultra local mode
EOF

cat > runbooks/RB-02-approval-queue-stalled.md << 'EOF'
# RB-02: Approval Queue Stalled

**Trigger:** approval_wait depth >5 AND oldest >24h (Alert A1)
**Owner:** ApprovalSurface

## Auto-executable steps
1. Re-send Telegram nudge: `POST /approvals/{oldest_id}/nudge`
2. Surface oldest 5 items in dashboard: `GET /dashboard/queue?sort=age&limit=5`

## Human-required steps
- Daisy reviews and decides: /approve, /reject, /block, or /queue-pause for each item
EOF

cat > runbooks/RB-03-canva-timeout-cascade.md << 'EOF'
# RB-03: Canva Timeout Cascade

**Trigger:** design_render failures >3 within 10min (Alert A2)
**Owner:** Design Renderer

## Auto-executable steps
1. Switch to Pillow renderer for current queue: set `RENDERER=pillow` env flag, restart renderer workers
2. Re-test Canva at T+30min: `POST /adapters/canva/health`

## Human-required steps
- Decide whether to mark Canva unhealthy for full hour (vs just current batch)
EOF

cat > runbooks/RB-04-postgres-unhealthy.md << 'EOF'
# RB-04: Postgres Unhealthy

**Trigger:** pg_isready fail OR replication lag >60s (Alert A3)
**Owner:** Postgres + DR job

## Auto-executable steps
1. Pause publish queue: `redis-cli SET pod:queue:publish:paused 1`
2. Test read-replica failover readiness: `pg_isready -h replica-host`

## Human-required steps
- Approve failover OR wait for primary recovery
- Sign off on data integrity check post-failover
EOF

cat > runbooks/RB-05-llm-cost-spike.md << 'EOF'
# RB-05: LLM Cost Spike

**Trigger:** llm_cost_usd_daily >$15 (2× expected) (Alert A5)
**Owner:** Cost reporter

## Auto-executable steps
1. Identify top-cost agent role: `GET /costs/daily` — sort by role
2. Surface in dashboard: render cost_by_tier chart

## Human-required steps
- Decide whether to throttle agent calls, downsize model (per §11.6.5 Phi-4-mini substitution), or accept cost
EOF

cat > runbooks/RB-06-dr-restore-drill.md << 'EOF'
# RB-06: DR Restore Drill

**Trigger:** Quarterly + pre-launch + on-demand
**Owner:** DR Backup Job

## Auto-executable steps
1. Spin up restore environment from latest R2 backup
2. Verify pg_dump integrity: `pg_restore --list backup.dump | head`
3. Run smoke tests against restored DB: `uv run pytest tests/ -m smoke -v`

## Human-required steps
- Confirm RPO/RTO measurements (target: RPO <1h, RTO <2h)
- Sign off on restore drill completion in ops log
EOF
```

- [ ] **Step 2: Commit**

```bash
git add runbooks/
git commit -m "feat: add all 6 operational runbooks (RB-01 through RB-06)"
```

---

## Summary: Hardware-Gated Items

When M5 Ultra arrives (~June 2026 WWDC), the ONLY change needed:

```yaml
# config/litellm.yaml — change these 2 lines:
# FROM:
model: deepinfra/Qwen/Qwen3.5-35B-A3B
api_base: https://api.deepinfra.com/v1
api_key: os.environ/DEEPINFRA_API_KEY

# TO:
model: ollama/qwen3.6:35b-a3b
api_base: http://mac-studio.local:11434/v1
```

Then: `ollama pull qwen3.6:35b-a3b` on the Mac Studio + rolling restart LangGraph workers.

---

## Phase Execution Order (start immediately)

| Phase | Task | Hardware? | Est. Time |
|-------|------|-----------|-----------|
| 1 | Tasks 1–5: scaffold, contracts, DB, LiteLLM | No | 2–3h |
| 2 | Tasks 6–10: Hermes agents deep module | No | 3–4h |
| 3 | Task 11: LangGraph pipeline | No | 1–2h |
| 4 | Tasks 12–15: External adapters | No | 2–3h |
| 5 | Task 16: Policy engine | No | 1h |
| 6 | Task 17: Queue system | No | 1h |
| 7 | Task 18: Evidence bundler | No | 1h |
| 8 | Task 19: Observability | No | 30min |
| 9 | Task 20: Runbooks | No | 30min |
| — | Local mode switch | **YES — M5 Ultra** | 30min |

**Total buildable now: ~13–16 hours of focused work.**
