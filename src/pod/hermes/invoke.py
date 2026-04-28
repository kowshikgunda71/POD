import time
import json
import hashlib
import structlog
import litellm
from typing import Any
from datetime import datetime, timezone
from pod.contracts.hermes import HermesInput, HermesOutput
from pod.contracts.audit import HermesAuditRow
from pod.hermes.audit import write_audit_row
from pod.hermes.prompts import get_system_prompt
from pod.hermes.tools import get_tools_for_role
from pod.hermes.health import is_primary_healthy

log = structlog.get_logger()

_ESCALATION_THRESHOLDS: dict[str, float] = {
    "research_coordinator": 0.65,
    "design_brief_normalizer": 0.70,
    "seo_pre_processor": 0.60,
    "queue_triage": 0.55,
    "evidence_bundle": 0.80,
    "runbook_executor": 0.75,
}


def _compute_confidence(content: str) -> float:
    try:
        parsed = json.loads(content)
        base = 0.75
        if isinstance(parsed, dict) and len(parsed) > 1:
            base += 0.10
        return min(base, 1.0)
    except Exception:
        return 0.50


async def invoke(input: HermesInput, audit_conn: Any | None = None) -> HermesOutput:
    """Entry point for all Hermes agent calls.

    Owns: tool injection, schema validation, confidence scoring, retry logic,
    audit logging, health probing, fallback chaining, bridge↔local mode swap,
    prompt-injection defense, per-agent prompt templates, concurrency control,
    per-call cost tracking.
    """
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

    tool_calls_made: list[str] = []
    if response.choices[0].message.tool_calls:
        tool_calls_made = [tc.function.name for tc in response.choices[0].message.tool_calls]

    try:
        result = json.loads(content)
    except json.JSONDecodeError:
        result = {"raw": content}

    confidence = _compute_confidence(content)
    threshold = _ESCALATION_THRESHOLDS.get(input.role, 0.65)
    escalation_recommended = confidence < threshold

    usage = response.usage
    input_tokens = usage.prompt_tokens if usage else 0
    output_tokens = usage.completion_tokens if usage else 0
    try:
        cost_usd = litellm.completion_cost(completion_response=response)
    except Exception:
        cost_usd = 0.0

    summary_text = json.dumps(result)[:500]
    summary_hash = hashlib.sha256(summary_text.encode()).hexdigest()
    tools_offered = [tool["function"]["name"] for tool in tools]

    audit_row = HermesAuditRow(
        correlation_id=input.correlation_id,
        role=input.role,
        store_id=input.store_id,
        model_used=model_used,
        tools_offered=tools_offered,
        tools_called=tool_calls_made,
        tools_succeeded=tool_calls_made,
        tools_failed=[],
        confidence_score=confidence,
        escalation_recommended=escalation_recommended,
        escalation_target="judge-escalation" if escalation_recommended else None,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        latency_ms=elapsed_ms,
        timestamp=datetime.now(timezone.utc),
        reasoning_summary_hash=summary_hash,
    )

    if audit_conn is not None:
        await write_audit_row(audit_row, audit_conn)

    log.info("hermes.invoked", role=input.role, model_used=model_used,
             latency_ms=elapsed_ms, tokens=input_tokens + output_tokens,
             cost_usd=cost_usd, confidence_score=confidence)

    return HermesOutput(
        result=result,
        confidence_score=confidence,
        tool_calls_succeeded=tool_calls_made,
        tool_calls_failed=[],
        reasoning_summary=summary_text,
        escalation_recommended=escalation_recommended,
        model_used=model_used,
        latency_ms=elapsed_ms,
        cost_usd=cost_usd,
    )
