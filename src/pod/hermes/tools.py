def _fn(name: str, description: str, params: dict) -> dict:
    return {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": params},
    }


_STR = {"type": "string"}
_ARR_STR = {"type": "array", "items": {"type": "string"}}


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props)}


_TOOL_REGISTRY: dict[str, list[dict]] = {
    "research_coordinator": [
        _fn(
            "obsidian_write",
            "Write a concept stub to the Obsidian vault",
            _obj({"title": _STR, "content": _STR, "tags": _ARR_STR}),
        ),
        _fn(
            "concept_score",
            "Score concept for originality, humor, IP risk, market fit",
            _obj({"concept_id": _STR, "title": _STR, "description": _STR}),
        ),
        _fn(
            "tag_enrich",
            "Add enriched tags to an existing concept stub",
            _obj({"concept_id": _STR, "additional_tags": _ARR_STR}),
        ),
    ],
    "design_brief_normalizer": [
        _fn(
            "brand_kit_lookup",
            "Fetch brand kit rules for the store",
            _obj({"store_id": _STR}),
        ),
        _fn(
            "template_match",
            "Match concept to closest Canva template",
            _obj({"concept_title": _STR, "product_type": _STR}),
        ),
        _fn(
            "spec_validate",
            "Validate a DesignSpec JSON before sending to renderer",
            _obj({"spec_json": _STR}),
        ),
    ],
    "seo_pre_processor": [
        _fn(
            "etsy_keyword_lookup",
            "Fetch keyword search volume estimates for Etsy",
            _obj({"keywords": _ARR_STR}),
        ),
        _fn(
            "competitor_tag_scan",
            "Scan top competitor listings for tag patterns",
            _obj({"niche": _STR, "limit": {"type": "integer"}}),
        ),
    ],
    "queue_triage": [
        _fn(
            "queue_inspect",
            "Read current depth and oldest message age for a queue",
            _obj({"queue_name": _STR}),
        ),
        _fn(
            "dlq_read",
            "Read items from the dead-letter queue",
            _obj({"queue_name": _STR, "limit": {"type": "integer"}}),
        ),
        _fn(
            "slack_notify",
            "Send a Slack notification",
            _obj({"channel": _STR, "message": _STR}),
        ),
    ],
    "evidence_bundle": [
        _fn(
            "r2_fetch_refs",
            "Fetch reference metadata from Cloudflare R2",
            _obj({"r2_keys": _ARR_STR}),
        ),
        _fn(
            "approval_lookup",
            "Look up the approval chain for a concept",
            _obj({"concept_id": _STR}),
        ),
        _fn(
            "hash_verify",
            "Verify SHA-256 hash of an asset at a given URL",
            _obj({"asset_url": _STR, "expected_hash": _STR}),
        ),
    ],
    "runbook_executor": [
        _fn("pg_query", "Run a read-only SELECT against Postgres", _obj({"sql": _STR})),
        _fn("redis_check", "Check a Redis key or list length", _obj({"key": _STR})),
        _fn(
            "queue_pause",
            "Pause processing of a named SQS queue",
            _obj({"queue_name": _STR, "reason": _STR}),
        ),
        _fn(
            "slack_post",
            "Post a message to a Slack channel",
            _obj({"channel": _STR, "message": _STR}),
        ),
    ],
    "concept_batch_scorer": [
        _fn(
            "concept_score_batch",
            "Score a batch of concept stubs for originality, humor, IP risk, and market fit",
            {
                "type": "object",
                "properties": {
                    "concepts": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "concept_id": {"type": "string"},
                                "title": {"type": "string"},
                                "description": {"type": "string"},
                                "tags": {"type": "array", "items": {"type": "string"}},
                            },
                            "required": ["concept_id", "title", "description"],
                        },
                    }
                },
                "required": ["concepts"],
            },
        ),
        _fn(
            "tag_enrich",
            "Add enriched Etsy tags to the top-ranked concepts",
            _obj({"concept_id": _STR, "additional_tags": _ARR_STR}),
        ),
        _fn(
            "obsidian_write",
            "Write batch scoring results to the Obsidian vault",
            _obj({"title": _STR, "content": _STR, "tags": _ARR_STR}),
        ),
    ],
    # NousResearch sidecar integration — operator_concierge uses read-only system
    # endpoints so Hermes Agent can answer ops questions without direct DB access
    "operator_concierge": [
        _fn(
            "system_health",
            "Get health status of all POD services (DB, Redis, Queue, Hermes)",
            _obj({"include_latency": {"type": "boolean"}}),
        ),
        _fn(
            "queue_stats",
            "Get current queue depth, processing count, and DLQ size",
            _obj({"queue_name": _STR}),
        ),
        _fn(
            "approval_list",
            "List all concepts pending operator approval",
            _obj({"limit": {"type": "integer"}, "store_id": _STR}),
        ),
        _fn(
            "approval_lookup",
            "Get full approval context for a concept (spec, SEO, policy, asset URL)",
            _obj({"concept_id": _STR}),
        ),
        _fn(
            "cost_summary",
            "Get today and this-week API cost vs budget",
            _obj({"period": _STR}),
        ),
        _fn(
            "audit_tail",
            "Read the last N Hermes audit rows for a role or concept",
            _obj({"limit": {"type": "integer"}, "role": _STR, "concept_id": _STR}),
        ),
        _fn(
            "runbook_list",
            "List all available runbooks with their trigger conditions",
            _obj({"filter_tag": _STR}),
        ),
        _fn(
            "concept_list",
            "List concepts in a given lifecycle state",
            _obj({"state": _STR, "store_id": _STR, "limit": {"type": "integer"}}),
        ),
        _fn(
            "listing_quality_audit",
            "Audit listing readiness using approval, SEO, policy, asset, and evidence context",
            _obj({"concept_id": _STR}),
        ),
        _fn(
            "model_cutover_checklist",
            "Return bridge-to-local model cutover checks and rollback criteria",
            _obj({"target_runtime": _STR}),
        ),
        _fn(
            "security_self_check",
            "Run read-only security checks for POD sidecar and service surfaces",
            _obj({"scope": _STR}),
        ),
        _fn(
            "self_healing_plan",
            "Create a safe self-healing plan without applying destructive actions",
            _obj({"scope": _STR, "include_commands": {"type": "boolean"}}),
        ),
    ],
    "listing_quality_auditor": [
        _fn(
            "approval_lookup",
            "Get full approval context for a concept (spec, SEO, policy, asset URL)",
            _obj({"concept_id": _STR}),
        ),
        _fn(
            "etsy_tag_validator",
            "Validate Etsy tags for count, trademark flags, and buyer-intent mix",
            _obj({"tags": _ARR_STR, "concept_title": _STR}),
        ),
        _fn(
            "policy_check_summary",
            "Fetch stored policy decision for a concept",
            _obj({"concept_id": _STR}),
        ),
        _fn(
            "asset_readiness_check",
            "Check asset preview URL existence and basic quality signals",
            _obj({"asset_url": _STR, "product_type": _STR}),
        ),
        _fn(
            "evidence_completeness_check",
            "Verify evidence bundle references are present and hashes match",
            _obj({"concept_id": _STR}),
        ),
        _fn(
            "audit_tail",
            "Read the last N Hermes audit rows for a concept to check confidence history",
            _obj({"concept_id": _STR, "limit": {"type": "integer"}}),
        ),
    ],
    "security_sentinel": [
        _fn(
            "system_health",
            "Get health status of all POD services (DB, Redis, Queue, Hermes)",
            _obj({"include_latency": {"type": "boolean"}}),
        ),
        _fn(
            "audit_tail",
            "Read the last N Hermes audit rows for a role or concept",
            _obj({"limit": {"type": "integer"}, "role": _STR, "concept_id": _STR}),
        ),
        _fn(
            "runbook_list",
            "List all available runbooks with their trigger conditions",
            _obj({"filter_tag": _STR}),
        ),
        _fn(
            "security_self_check",
            "Run read-only security checks for POD sidecar and service surfaces",
            _obj({"scope": _STR}),
        ),
        _fn(
            "self_healing_plan",
            "Create a safe self-healing plan without applying destructive actions",
            _obj({"scope": _STR, "include_commands": {"type": "boolean"}}),
        ),
    ],
}


def get_tools_for_role(role: str) -> list[dict]:
    if role not in _TOOL_REGISTRY:
        raise ValueError(f"No tools registered for role: {role}")
    return _TOOL_REGISTRY[role]
