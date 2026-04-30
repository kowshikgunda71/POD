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
import structlog
import litellm
from typing import Any
from datetime import datetime, timezone
from pathlib import Path

from pod.contracts.hermes import HermesInput, HermesOutput
from pod.contracts.audit import HermesAuditRow
from pod.hermes.audit import write_audit_row
from pod.hermes.prompts import get_system_prompt
from pod.hermes.tools import get_tools_for_role
from pod.hermes.health import is_primary_healthy
from pod.hermes.executor import execute_tool_calls
from pod.sidecar.operator_tools import register_operator_tool_impls

log = structlog.get_logger()

MAX_TURNS = 5  # agentic loop cap — prevents runaway tool chaining

_ESCALATION_THRESHOLDS: dict[str, float] = {
    "research_coordinator": 0.65,
    "design_brief_normalizer": 0.70,
    "seo_pre_processor": 0.60,
    "queue_triage": 0.55,
    "evidence_bundle": 0.80,
    "runbook_executor": 0.75,
    "operator_concierge": 0.60,
}

# Skills base path — resolved relative to repo root
_SKILLS_DIR = Path(__file__).parent.parent.parent.parent / "skills"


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


async def invoke(input: HermesInput, audit_conn: Any | None = None) -> HermesOutput:
    start_ms = int(time.time() * 1000)
    if input.role == "operator_concierge":
        register_operator_tool_impls()

    primary_healthy = await is_primary_healthy()
    model = "hermes-primary" if primary_healthy else "hermes-fallback-1"

    system_prompt = get_system_prompt(input.role)
    tools = get_tools_for_role(input.role)

    messages: list[dict] = [
        {"role": "system", "content": system_prompt},
    ]

    # Inject procedural skills into context before the task (NousResearch skill pattern)
    if input.skill_refs:
        skill_context = _build_skill_context(input.skill_refs)
        if skill_context:
            messages.append({
                "role": "user",
                "content": f"[PROCEDURAL SKILL CONTEXT — apply these guidelines to your task]\n\n{skill_context}",
            })
            messages.append({"role": "assistant", "content": "Understood. I'll apply those guidelines."})

    messages.append({"role": "user", "content": input.task_prompt})

    log.info("hermes.invoked", role=input.role, model=model,
             correlation_id=input.correlation_id,
             skill_refs=input.skill_refs or [])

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
            response = await litellm.acompletion(
                model=model,
                messages=messages,
                tools=tools,
                tool_choice="auto",
            )
        except Exception as exc:
            completion_failed = True
            tool_calls_failed.append("llm_completion")
            content = json.dumps(
                {
                    "error_type": "llm_call_failed",
                    "message": str(exc),
                    "role": input.role,
                    "model": model,
                    "recommended_action": "escalate_to_operator",
                }
            )
            log.error("hermes.completion_failed", role=input.role, model=model, error=str(exc))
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
        messages.append({
            "role": "assistant",
            "content": msg.content,
            "tool_calls": [tc.model_dump() for tc in msg.tool_calls],
        })

        # Execute all requested tools and feed results back into the thread
        dispatched = await execute_tool_calls(msg.tool_calls)
        for tc_id, tool_name, result in dispatched:
            tool_calls_made.append(tool_name)
            tool_call_results.append({"tool": tool_name, "tc_id": tc_id, **result})
            if not result.get("ok", True):
                tool_calls_failed.append(tool_name)
            messages.append({
                "role": "tool",
                "tool_call_id": tc_id,
                "content": json.dumps(result),
            })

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

    log.info("hermes.completed", role=input.role, model_used=model_used,
             latency_ms=elapsed_ms,
             tokens=total_input_tokens + total_output_tokens,
             cost_usd=total_cost_usd,
             confidence_score=confidence,
             turns_used=turns_used,
             tool_calls=len(tool_calls_made))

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
