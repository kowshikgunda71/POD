---
name: model_cutover_planner
description: Plan and verify POD migration from bridge-mode cloud inference to local Mac Studio or GPU inference
version: 1.0.0
roles: [operator_concierge, queue_triage, runbook_executor]
recommended_hub_skills: [mlops/inference/llama-cpp, mlops/inference/vllm, mlops/inference/outlines]
---

# Model Cutover Planner Skill

## Purpose

Use this when preparing to switch POD from bridge mode (`DeepInfra` / cloud
provider) to local inference on the new Mac Studio or another GPU host.

## Cutover Stages

### 1. Freeze and Baseline
- Pause non-critical generation jobs.
- Record current routing config from `config/litellm.yaml`.
- Run a small baseline set through bridge mode and save:
  - latency_ms
  - cost_usd
  - confidence_score
  - JSON validity
  - policy failure rate

### 2. Local Model Bring-Up
- For Apple Silicon, prefer Hermes-compatible GGUF through `llama.cpp`.
- For Linux GPU/DGX, prefer OpenAI-compatible `vLLM`.
- Keep bridge mode configured as fallback until local mode passes soak tests.
- Use structured generation (`outlines` or equivalent) for contract-heavy outputs.

### 3. Contract Verification
Run representative prompts for:
- `research_coordinator`
- `design_brief_normalizer`
- `seo_pre_processor`
- `queue_triage`
- `evidence_bundle`
- `operator_concierge`

Each output must validate against the expected Pydantic contract or JSON shape.

### 4. Canary Routing
- Route only `queue_triage` and `operator_concierge` first.
- Then route `research_coordinator`.
- Route `design_brief_normalizer` and `seo_pre_processor` last because they affect listing quality.
- Keep `runbook_executor` conservative; destructive actions remain human-gated.

### 5. Rollback Criteria
Rollback immediately if any of these occur:
- JSON validity below 98 percent
- average latency exceeds bridge mode by more than 3x for interactive operator tasks
- `confidence_score` median drops by more than 0.10
- policy review/fail rate spikes unexpectedly
- operator_concierge omits human confirmation on approval or mutation flows

## Output Format

Return:
```json
{
  "cutover_stage": "baseline | bringup | contract_verification | canary | rollback",
  "recommended_next_step": "string",
  "checks_to_run": [],
  "rollback_required": false,
  "requires_human_confirmation": true
}
```

## Rules

- Never remove bridge fallback until local inference has passed canary.
- Never cut over publish-adjacent roles first.
- Always preserve audit logging and cost/latency metrics across the cutover.
