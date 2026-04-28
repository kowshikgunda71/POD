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
