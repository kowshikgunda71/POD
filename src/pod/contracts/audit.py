from pydantic import BaseModel, Field
from datetime import datetime
from ulid import ULID
from pod.contracts.hermes import AgentRole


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
