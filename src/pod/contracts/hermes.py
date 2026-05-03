from pydantic import BaseModel, Field
from typing import Literal

AgentRole = Literal[
    "research_coordinator",
    "design_brief_normalizer",
    "seo_pre_processor",
    "queue_triage",
    "evidence_bundle",
    "runbook_executor",
    "operator_concierge",  # NousResearch sidecar integration — ops + approval concierge
    "security_sentinel",  # Hermes/OpenClaw sidecar security self-check + safe healing plans
    "concept_batch_scorer",  # batch score multiple concept stubs in one invoke() call
    "listing_quality_auditor",  # pre-approval audit: SEO, policy, asset, evidence completeness
]


class HermesInput(BaseModel):
    role: AgentRole
    task_prompt: str = Field(min_length=1, max_length=8000)
    store_id: str
    context_refs: list[str] = []
    correlation_id: str
    skill_refs: list[
        str
    ] = []  # procedural skill files to inject as context (agentskills.io)
    session_id: str | None = None  # cross-session memory key for operator continuity


class HermesOutput(BaseModel):
    result: dict
    confidence_score: float = Field(ge=0.0, le=1.0)
    tool_calls_succeeded: list[str]
    tool_calls_failed: list[str]
    tool_call_results: list[
        dict
    ] = []  # actual tool execution payloads from agentic loop
    reasoning_summary: str = Field(max_length=500)
    escalation_recommended: bool
    model_used: str
    latency_ms: int
    cost_usd: float
    turns_used: int = (
        1  # agentic loop turns consumed (1 = single-shot, >1 = multi-turn)
    )
