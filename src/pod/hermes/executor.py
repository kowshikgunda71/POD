"""
Tool dispatcher for the Hermes multi-turn agentic loop.

NousResearch Hermes Agent pattern: execute_code collapses multi-step pipelines into
fewer inference calls by actually running tools between turns rather than deferring
all execution to the caller. This module owns that dispatch layer.

Stubs are safe in development — they log and return structured mock data.
Register real implementations via register_tool_impl() as infra comes online.
"""

import json
import structlog
from typing import Any, Callable, Awaitable

log = structlog.get_logger()

# Structured stub responses — realistic shape so the LLM can reason over results
_STUBS: dict[str, dict] = {
    # concept_batch_scorer tools
    "concept_score_batch": {
        "ranked": [
            {
                "concept_id": "stub-001",
                "title": "Objection Overruled Mug",
                "overall_score": 0.80,
                "humor_strength": "strong",
                "ip_risk": "low",
                "market_fit": 0.78,
                "originality": 0.75,
                "tags": ["lawyer mug", "courtroom humor", "attorney gift"],
                "escalation_needed": False,
                "rationale": "Strong niche appeal, low IP risk, clear buyer intent.",
            },
            {
                "concept_id": "stub-002",
                "title": "Habeas Corpus T-Shirt",
                "overall_score": 0.68,
                "humor_strength": "medium",
                "ip_risk": "low",
                "market_fit": 0.65,
                "originality": 0.70,
                "tags": ["law school gift", "legal humor tee"],
                "escalation_needed": False,
                "rationale": "Solid concept but narrower audience than mug.",
            },
        ],
        "batch_confidence": 0.76,
        "top_pick_concept_id": "stub-001",
        "escalation_summary": "No concepts require escalation.",
    },
    # research_coordinator tools
    "obsidian_write": {"written": True, "vault_path": "POD/concepts/stub.md"},
    "concept_score": {
        "score": 0.72,
        "ip_risk": "low",
        "humor_strength": "medium",
        "market_fit": 0.68,
        "originality": 0.70,
    },
    "tag_enrich": {
        "enriched_tags": ["law humor", "lawyer gift", "legal mug", "attorney funny"]
    },
    # design_brief_normalizer tools
    "brand_kit_lookup": {
        "fonts": ["Montserrat", "Playfair Display"],
        "colors": ["#1a1a2e", "#f5f5f5", "#e94560"],
        "logo_ref": "r2://brand/logo-v2.svg",
    },
    "template_match": {
        "template_id": "law-humor-tee-v2",
        "confidence": 0.81,
        "alternatives": [],
    },
    "spec_validate": {"valid": True, "warnings": [], "errors": []},
    # seo_pre_processor tools
    "etsy_keyword_lookup": {
        "keywords": [
            {"kw": "lawyer mug", "volume": "medium", "competition": "low"},
            {"kw": "funny law gift", "volume": "high", "competition": "medium"},
            {"kw": "attorney humor tshirt", "volume": "medium", "competition": "low"},
        ]
    },
    "competitor_tag_scan": {
        "top_tags": [
            "lawyer gift",
            "attorney humor",
            "law school graduation",
            "legal mug",
            "bar exam",
        ],
        "niche_saturation": "medium",
    },
    # queue_triage tools
    "queue_inspect": {"depth": 3, "oldest_msg_age_seconds": 300, "processing": 1},
    "dlq_read": {"items": [], "total": 0},
    "slack_notify": {"sent": True, "ts": "stub-ts-001"},
    # evidence_bundle tools
    "r2_fetch_refs": {"refs": [], "missing": []},
    "approval_lookup": {"status": "pending", "chain": [], "approver": "Daisy"},
    "hash_verify": {"verified": True, "hash_match": True},
    # runbook_executor tools
    "pg_query": {"rows": [], "count": 0, "query_ok": True},
    "redis_check": {"exists": False, "ttl": -1, "value": None},
    "queue_pause": {"paused": True, "queue": "stub-queue"},
    "slack_post": {"sent": True, "ts": "stub-ts-002"},
    # operator_concierge tools (NousResearch sidecar integration)
    "system_health": {
        "status": "healthy",
        "services": {"db": "up", "redis": "up", "queue": "up", "hermes": "up"},
        "uptime_hours": 0,
    },
    "queue_stats": {"pending": 0, "processing": 0, "dlq": 0, "paused": False},
    "approval_list": {"pending_approvals": [], "total": 0, "oldest_age_hours": 0},
    "cost_summary": {
        "today_usd": 0.0,
        "week_usd": 0.0,
        "budget_remaining_usd": 50.0,
        "budget_pct_used": 0.0,
    },
    "runbook_list": {
        "runbooks": [
            "RB-01-queue-stall",
            "RB-02-hermes-fallback",
            "RB-03-etsy-rate-limit",
            "RB-04-printify-timeout",
            "RB-05-r2-upload-fail",
            "RB-06-telegram-bot-down",
        ],
    },
    "audit_tail": {"rows": [], "count": 0},
    "concept_list": {"concepts": [], "total": 0, "states": {}},
    # listing_quality_auditor tools
    "etsy_tag_validator": {
        "valid": True,
        "tag_count": 5,
        "trademark_flags": [],
        "buyer_intent_present": True,
        "niche_tags": ["lawyer", "attorney"],
        "product_tags": ["mug", "gift"],
        "warnings": [],
    },
    "policy_check_summary": {
        "decision": "pass",
        "rationale": "No IP risk or policy violations detected in stub mode.",
        "checked_rules": [],
    },
    "asset_readiness_check": {
        "asset_exists": True,
        "product_type": "mug",
        "resolution_ok": True,
        "contrast_ok": True,
        "warnings": [],
    },
    "evidence_completeness_check": {
        "bundle_exists": False,
        "hermes_audit_refs": [],
        "hash_verified": False,
        "missing_fields": ["evidence_bundle_id"],
        "warnings": ["evidence_bundle_id not yet set — publish_node has not run"],
    },
}

ToolImpl = Callable[[dict], Awaitable[dict]]
_REAL_IMPLS: dict[str, ToolImpl] = {}


def register_tool_impl(name: str, fn: ToolImpl) -> None:
    """Register a real tool implementation to replace its stub.

    Call this at startup once the relevant infrastructure is available.
    Example:
        register_tool_impl("pg_query", my_pg_query_fn)
    """
    _REAL_IMPLS[name] = fn


async def execute_tool(name: str, arguments: dict) -> dict:
    """Execute a single tool call. Returns {"ok": bool, "result": ..., "stub": bool}."""
    log.info("hermes.tool_execute", tool=name, args=list(arguments.keys()))

    real_impl = _REAL_IMPLS.get(name)
    if real_impl is not None:
        try:
            result = await real_impl(arguments)
            log.info("hermes.tool_succeeded", tool=name)
            return {"ok": True, "result": result, "stub": False}
        except Exception as exc:
            log.error("hermes.tool_failed", tool=name, error=str(exc))
            return {"ok": False, "error": str(exc), "stub": False}

    stub = _STUBS.get(name, {"note": f"no stub registered for tool '{name}'"})
    log.info("hermes.tool_stub", tool=name)
    return {"ok": True, "result": stub, "stub": True}


async def execute_tool_calls(tool_calls: list[Any]) -> list[tuple[str, str, dict]]:
    """Execute a batch of LiteLLM tool call objects.

    Returns list of (tool_call_id, tool_name, result_dict) for appending
    to the message thread.
    """
    results = []
    for tc in tool_calls:
        name = tc.function.name
        try:
            args = json.loads(tc.function.arguments)
        except Exception:
            args = {}
        result = await execute_tool(name, args)
        results.append((tc.id, name, result))
    return results
