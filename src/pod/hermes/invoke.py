"""
Hermes deep module — single entry point for all agent calls.

Owns: tool injection, schema validation, confidence scoring, multi-turn agentic loop,
real tool dispatch, audit logging, health probing, fallback chaining, bridge↔local
mode swap, prompt-injection defense, per-agent prompt templates, skill injection,
concurrency control, per-call cost tracking.

NousResearch Hermes Agent integration: the multi-turn loop (execute_tool_calls between
LLM turns) collapses what would otherwise be multi-step caller logic into a single
invoke() call, mirroring the execute_code pattern from NousResearch's agentic design.
"""

import time
import json
import hashlib
import asyncio
import structlog
import litellm
import yaml
from typing import Any
from datetime import datetime, timezone
from pathlib import Path
from litellm.router import Router

from pod.contracts.hermes import HermesInput, HermesOutput
from pod.contracts.audit import HermesAuditRow
from pod.hermes.audit import write_audit_row
from pod.hermes.prompts import get_system_prompt
from pod.hermes.tools import get_tools_for_role
from pod.hermes.executor import execute_tool_calls
from pod.sidecar.operator_tools import register_operator_tool_impls

log = structlog.get_logger()

MAX_TURNS = 5  # agentic loop cap — prevents runaway tool chaining
COMPLETION_TIMEOUT_S = 60
COMPLETION_RETRY_DELAY_S = 0.2

# Per-role model routing — primary and fallback from litellm.yaml tiers.
# Orchestrator: GPT-4o → Claude Sonnet  (reasoning, human-facing, high-stakes)
# Researcher:   GPT-4o-mini → Claude Haiku  (scoring, research, SEO)
# Worker-*:     Claude Haiku → Claude Sonnet  (structured tasks; swap to Ollama when hardware arrives)
_ROLE_MODELS: dict[str, tuple[str, str]] = {
    "operator_concierge": ("orchestrator-primary", "orchestrator-fallback"),
    "listing_quality_auditor": ("orchestrator-primary", "orchestrator-fallback"),
    "runbook_executor": ("orchestrator-primary", "orchestrator-fallback"),
    "security_sentinel": ("orchestrator-primary", "orchestrator-fallback"),
    "research_coordinator": ("researcher-primary", "researcher-fallback"),
    "concept_batch_scorer": ("researcher-primary", "researcher-fallback"),
    "design_brief_normalizer": ("worker-design", "orchestrator-fallback"),
    "seo_pre_processor": ("worker-seo", "orchestrator-fallback"),
    "queue_triage": ("worker-ops", "orchestrator-fallback"),
    "evidence_bundle": ("worker-evidence", "orchestrator-fallback"),
}

_ESCALATION_THRESHOLDS: dict[str, float] = {
    "research_coordinator": 0.65,
    "design_brief_normalizer": 0.70,
    "seo_pre_processor": 0.60,
    "queue_triage": 0.55,
    "evidence_bundle": 0.80,
    "runbook_executor": 0.75,
    "operator_concierge": 0.60,
    "security_sentinel": 0.85,
    "concept_batch_scorer": 0.65,
    "listing_quality_auditor": 0.75,  # pre-approval: high bar before surfacing to operator
}

# Skills base path — resolved relative to repo root
_SKILLS_DIR = Path(__file__).parent.parent.parent.parent / "skills"
_CONFIG_PATH = Path(__file__).parent.parent.parent.parent / "config" / "litellm.yaml"


def _load_router() -> Router:
    config = yaml.safe_load(_CONFIG_PATH.read_text())
    return Router(
        model_list=config["model_list"],
        **config.get("router_settings", {}),
    )


_router = _load_router()


class CompletionFailoverExhausted(Exception):
    def __init__(self, failures: list[dict[str, Any]]):
        self.failures = failures
        super().__init__(failures[-1]["message"] if failures else "completion failed")


def _compute_confidence(content: str) -> float:
    try:
        parsed = json.loads(content)
        base = 0.75
        if isinstance(parsed, dict) and len(parsed) > 1:
            base += 0.10
        return min(base, 1.0)
    except Exception:
        return 0.50


def _load_skill(skill_ref: str) -> str | None:
    """Load a skill file by name (e.g. 'ops_copilot' → skills/ops_copilot.md)."""
    path = _SKILLS_DIR / f"{skill_ref}.md"
    if path.exists():
        return path.read_text()
    log.warning("hermes.skill_missing", skill_ref=skill_ref)
    return None


def _build_skill_context(skill_refs: list[str]) -> str:
    """Concatenate injected skill files into a context block."""
    parts = []
    for ref in skill_refs:
        content = _load_skill(ref)
        if content:
            parts.append(f"## Skill: {ref}\n{content}")
    return "\n\n".join(parts)


def _models_for_role(role: str) -> list[str]:
    """Return [primary, primary-retry, fallback] for a role's assigned tier."""
    primary, fallback = _ROLE_MODELS.get(
        role, ("orchestrator-primary", "orchestrator-fallback")
    )
    return [primary, primary, fallback]


async def _completion_with_failover(
    *,
    role: str,
    messages: list[dict],
    tools: list[dict],
) -> tuple[Any, str, list[dict[str, Any]]]:
    failures: list[dict[str, Any]] = []
    candidates = _models_for_role(role)

    for attempt, candidate in enumerate(candidates, start=1):
        try:
            response = await _router.acompletion(  # pyright: ignore[reportCallIssue, reportArgumentType]
                model=candidate,
                messages=messages,  # pyright: ignore[reportArgumentType]
                tools=tools,
                tool_choice="auto",
                timeout=COMPLETION_TIMEOUT_S,
            )
            if failures:
                log.warning(
                    "hermes.completion_recovered",
                    model=candidate,
                    attempt=attempt,
                    previous_failures=failures,
                )
            return response, candidate, failures
        except Exception as exc:
            failure = {
                "model": candidate,
                "attempt": attempt,
                "error_type": type(exc).__name__,
                "message": str(exc),
            }
            failures.append(failure)
            log.warning("hermes.completion_attempt_failed", **failure)
            if attempt < len(candidates):
                await asyncio.sleep(COMPLETION_RETRY_DELAY_S * attempt)

    raise CompletionFailoverExhausted(failures)


async def invoke(input: HermesInput, audit_conn: Any | None = None) -> HermesOutput:
    start_ms = int(time.time() * 1000)
    if input.role in {"operator_concierge", "security_sentinel"}:
        register_operator_tool_impls()

    # Role determines the model tier — no global health probe needed.
    # litellm failover handles provider outages within each tier.
    primary_model, _ = _ROLE_MODELS.get(
        input.role, ("orchestrator-primary", "orchestrator-fallback")
    )
    model = primary_model

    system_prompt = get_system_prompt(input.role)
    tools = get_tools_for_role(input.role)

    messages: list[dict] = [
        {"role": "system", "content": system_prompt},
    ]

    # Inject procedural skills into context before the task (NousResearch skill pattern)
    if input.skill_refs:
        skill_context = _build_skill_context(input.skill_refs)
        if skill_context:
            messages.append(
                {
                    "role": "user",
                    "content": f"[PROCEDURAL SKILL CONTEXT — apply these guidelines to your task]\n\n{skill_context}",
                }
            )
            messages.append(
                {
                    "role": "assistant",
                    "content": "Understood. I'll apply those guidelines.",
                }
            )

    messages.append({"role": "user", "content": input.task_prompt})

    log.info(
        "hermes.invoked",
        role=input.role,
        model=model,
        correlation_id=input.correlation_id,
        skill_refs=input.skill_refs or [],
    )

    # Accumulators across turns
    tool_calls_made: list[str] = []
    tool_calls_failed: list[str] = []
    tool_call_results: list[dict] = []
    content = "{}"
    model_used = model
    total_input_tokens = 0
    total_output_tokens = 0
    total_cost_usd = 0.0
    turns_used = 0
    completion_failed = False

    # Multi-turn agentic loop — tools are executed between turns so the LLM
    # reasons over real results rather than imagining them (NousResearch pattern)
    for _turn in range(MAX_TURNS):
        turns_used += 1

        try:
            (
                response,
                requested_model,
                completion_failures,
            ) = await _completion_with_failover(
                role=input.role,
                messages=messages,
                tools=tools,
            )
            model = requested_model
            if completion_failures:
                tool_call_results.append(
                    {
                        "tool": "llm_completion",
                        "tc_id": f"completion-recovery-{turns_used}",
                        "ok": True,
                        "stub": False,
                        "result": {
                            "recovered": True,
                            "model": requested_model,
                            "failures": completion_failures,
                        },
                    }
                )
        except CompletionFailoverExhausted as exc:
            completion_failed = True
            tool_calls_failed.append("llm_completion")
            content = json.dumps(
                {
                    "error_type": "llm_call_failed",
                    "message": str(exc),
                    "role": input.role,
                    "model": exc.failures[-1]["model"] if exc.failures else model,
                    "failures": exc.failures,
                    "recommended_action": "escalate_to_operator",
                }
            )
            log.error(
                "hermes.completion_failed",
                role=input.role,
                model=model,
                failures=exc.failures,
            )
            break

        usage = response.usage
        total_input_tokens += usage.prompt_tokens if usage else 0
        total_output_tokens += usage.completion_tokens if usage else 0
        try:
            total_cost_usd += litellm.completion_cost(completion_response=response)
        except Exception:
            pass

        model_used = response.model or model
        msg = response.choices[0].message
        content = msg.content or "{}"

        if not msg.tool_calls:
            break  # agent finished — no more tool calls requested

        # Append assistant message with pending tool calls
        messages.append(
            {
                "role": "assistant",
                "content": msg.content,
                "tool_calls": [tc.model_dump() for tc in msg.tool_calls],
            }
        )

        # Execute all requested tools and feed results back into the thread
        dispatched = await execute_tool_calls(msg.tool_calls)
        for tc_id, tool_name, result in dispatched:
            tool_calls_made.append(tool_name)
            tool_call_results.append({"tool": tool_name, "tc_id": tc_id, **result})
            if not result.get("ok", True):
                tool_calls_failed.append(tool_name)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": json.dumps(result),
                }
            )

    elapsed_ms = int(time.time() * 1000) - start_ms

    try:
        result_dict = json.loads(content)
    except json.JSONDecodeError:
        result_dict = {"raw": content}

    confidence = 0.0 if completion_failed else _compute_confidence(content)
    threshold = _ESCALATION_THRESHOLDS.get(input.role, 0.65)
    escalation_recommended = completion_failed or confidence < threshold

    summary_text = json.dumps(result_dict)[:500]
    summary_hash = hashlib.sha256(summary_text.encode()).hexdigest()
    tools_offered = [tool["function"]["name"] for tool in tools]
    tool_calls_succeeded = [t for t in tool_calls_made if t not in tool_calls_failed]

    audit_row = HermesAuditRow(
        correlation_id=input.correlation_id,
        role=input.role,
        store_id=input.store_id,
        model_used=model_used,
        tools_offered=tools_offered,
        tools_called=tool_calls_made,
        tools_succeeded=tool_calls_succeeded,
        tools_failed=tool_calls_failed,
        confidence_score=confidence,
        escalation_recommended=escalation_recommended,
        escalation_target="judge-escalation" if escalation_recommended else None,
        input_tokens=total_input_tokens,
        output_tokens=total_output_tokens,
        cost_usd=total_cost_usd,
        latency_ms=elapsed_ms,
        timestamp=datetime.now(timezone.utc),
        reasoning_summary_hash=summary_hash,
    )

    if audit_conn is not None:
        await write_audit_row(audit_row, audit_conn)

    log.info(
        "hermes.completed",
        role=input.role,
        model_used=model_used,
        latency_ms=elapsed_ms,
        tokens=total_input_tokens + total_output_tokens,
        cost_usd=total_cost_usd,
        confidence_score=confidence,
        turns_used=turns_used,
        tool_calls=len(tool_calls_made),
    )

    return HermesOutput(
        result=result_dict,
        confidence_score=confidence,
        tool_calls_succeeded=tool_calls_succeeded,
        tool_calls_failed=tool_calls_failed,
        tool_call_results=tool_call_results,
        reasoning_summary=summary_text,
        escalation_recommended=escalation_recommended,
        model_used=model_used,
        latency_ms=elapsed_ms,
        cost_usd=total_cost_usd,
        turns_used=turns_used,
    )
