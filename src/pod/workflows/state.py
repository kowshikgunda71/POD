from typing import TypedDict, Literal, Any

ListingStateValue = Literal[
    "concept_ingested",
    "research_complete",
    "design_spec_ready",
    "render_started",
    "design_rendered",
    "seo_complete",
    "policy_checked",
    "audit_complete",
    "approval_requested",
    "needs_edits",
    "snoozed",
    "approved",
    "published",
    "mock_published",
    "dry_run_published",
    "publish_recovery_required",
    "rejected",
    "blocked",
    "dead_letter",
]


class _ListingStateRequired(TypedDict):
    concept_id: str
    store_id: str


class ListingState(_ListingStateRequired, total=False):
    correlation_id: str
    thread_id: str
    current_state: ListingStateValue
    concept_data: dict[str, Any]
    design_spec: dict[str, Any]
    rendered_asset_url: str
    seo_data: dict[str, Any]
    hermes_runs: list[dict[str, Any]]
    policy_decision: dict[str, Any]
    audit_result: dict[str, Any]
    approval_id: str
    listing_id: str
    evidence_bundle_id: str
    publish_idempotency_key: str
    evidence_error: str | None
    recovery_required_at: str
    owner_edit: dict[str, Any] | None
    needs_edits: dict[str, Any] | None
    approval_publish_context: dict[str, Any]
    concept_created_at: str
    design_rendered_at: str
    approved_at: str
    published_at: str
    error: str | None
