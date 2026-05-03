import structlog
from pod.contracts.audit import HermesAuditRow
from pod.db import hermes_tool_calls

log = structlog.get_logger()


async def write_audit_row(row: HermesAuditRow, conn) -> None:
    await conn.execute(
        hermes_tool_calls.insert().values(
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
        )
    )
    log.info(
        "hermes.tool_call",
        audit_id=row.audit_id,
        role=row.role,
        model_used=row.model_used,
        cost_usd=row.cost_usd,
    )
