from typing import TypedDict, Literal, Any

ListingStateValue = Literal[
    "concept_ingested",
    "research_complete",
    "design_spec_ready",
    "design_rendered",
    "seo_complete",
    "policy_checked",
    "audit_complete",
    "approval_requested",
    "approved",
    "published",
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
    error: str | None
