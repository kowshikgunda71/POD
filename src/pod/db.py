from sqlalchemy import (
    MetaData,
    Table,
    Column,
    CheckConstraint,
    ForeignKey,
    UniqueConstraint,
    String,
    Float,
    Integer,
    Boolean,
    DateTime,
    JSON,
    Text,
    func,
)
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

try:
    from pgvector.sqlalchemy import Vector as _Vector  # pyright: ignore[reportMissingImports]

    EMBEDDING_DIM = 1536
    _embedding_col = lambda: Column("embedding", _Vector(EMBEDDING_DIM), nullable=True)  # noqa: E731
except ImportError:
    _embedding_col = lambda: Column("embedding", JSON, nullable=True)  # noqa: E731

metadata = MetaData()

LISTING_STATES = (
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
)

CONCEPT_STATUSES = ("pending", "scored", "approved_for_listing", "rejected", "listed")
CONCEPT_SOURCES = ("daisy", "hermes", "manual", "batch")

APPROVAL_DECISIONS = ("approve", "reject", "block")
OWNER_EDIT_STATUSES = ("draft", "submitted", "superseded")
WORKFLOW_RESUME_OUTBOX_STATUSES = ("pending", "in_progress", "succeeded", "failed")


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


listings = Table(
    "listings",
    metadata,
    Column("listing_id", String, primary_key=True),
    Column("concept_id", String, nullable=False, index=True),
    Column("store_id", String, nullable=False),
    Column("state", String, nullable=False, default="concept_ingested"),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), onupdate=func.now()),
    Column("metadata", JSON, default={}),
    CheckConstraint(
        f"state IN ({_quoted(LISTING_STATES)})",
        name="ck_listings_state_valid",
    ),
)

hermes_tool_calls = Table(
    "hermes_tool_calls",
    metadata,
    Column("audit_id", String, primary_key=True),
    Column("correlation_id", String, nullable=False, index=True),
    Column("role", String, nullable=False),
    Column("store_id", String),
    Column("model_used", String, nullable=False),
    Column("tools_offered", JSON, default=[]),
    Column("tools_called", JSON, default=[]),
    Column("tools_succeeded", JSON, default=[]),
    Column("tools_failed", JSON, default=[]),
    Column("confidence_score", Float, nullable=False),
    Column("escalation_recommended", Boolean, nullable=False),
    Column("escalation_target", String),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost_usd", Float, nullable=False),
    Column("latency_ms", Integer, nullable=False),
    Column("timestamp", DateTime(timezone=True), nullable=False),
    Column("reasoning_summary_hash", String, nullable=False),
)

evidence_bundles = Table(
    "evidence_bundles",
    metadata,
    Column("evidence_bundle_id", String, primary_key=True),
    Column("concept_id", String, nullable=False, index=True),
    Column("store_id", String, nullable=False),
    Column("listing_id", String, nullable=False),
    Column("marketplace", String, nullable=False),
    Column("bundle_hash", String, nullable=False),
    Column("r2_key", String, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("payload", JSON, nullable=False),
)

approvals = Table(
    "approvals",
    metadata,
    Column("approval_id", String, primary_key=True),
    Column("concept_id", String, nullable=False, index=True),
    Column("listing_id", String),
    Column("design_version_id", String, nullable=False),
    Column("thread_id", String),
    Column("decision", String),
    Column("decided_by", String),
    Column("requested_at", DateTime(timezone=True), server_default=func.now()),
    Column("decided_at", DateTime(timezone=True)),
    CheckConstraint(
        f"decision IS NULL OR decision IN ({_quoted(APPROVAL_DECISIONS)})",
        name="ck_approvals_decision_valid",
    ),
    UniqueConstraint(
        "concept_id",
        "design_version_id",
        name="uq_approvals_concept_design_version",
    ),
)

workflow_resume_outbox = Table(
    "workflow_resume_outbox",
    metadata,
    Column("outbox_id", String, primary_key=True),
    Column(
        "approval_id",
        String,
        ForeignKey("approvals.approval_id"),
        nullable=False,
        index=True,
    ),
    Column("concept_id", String, nullable=False, index=True),
    Column("thread_id", String, nullable=False, index=True),
    Column("decision", String, nullable=False),
    Column("status", String, nullable=False),
    Column("attempt_count", Integer, nullable=False, default=0),
    Column("last_error", String),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), onupdate=func.now()),
    Column("completed_at", DateTime(timezone=True)),
    CheckConstraint(
        f"decision IN ({_quoted(APPROVAL_DECISIONS)})",
        name="ck_workflow_resume_outbox_decision_valid",
    ),
    CheckConstraint(
        f"status IN ({_quoted(WORKFLOW_RESUME_OUTBOX_STATUSES)})",
        name="ck_workflow_resume_outbox_status_valid",
    ),
)

owner_edit_drafts = Table(
    "owner_edit_drafts",
    metadata,
    Column("draft_id", String, primary_key=True),
    Column("concept_id", String, nullable=False, index=True),
    Column("approval_id", String, ForeignKey("approvals.approval_id"), nullable=False),
    Column(
        "base_listing_id", String, ForeignKey("listings.listing_id"), nullable=False
    ),
    Column("base_design_version_id", String, nullable=False),
    Column("status", String, nullable=False),
    Column("requested_by", String, nullable=False),
    Column("edit_intent", String, nullable=False),
    Column("manual_patch", JSON, default=dict),
    Column("agent_patch", JSON, default=dict),
    Column("merged_metadata", JSON, nullable=False),
    Column("diff", JSON, default=dict),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("submitted_at", DateTime(timezone=True)),
    CheckConstraint(
        f"status IN ({_quoted(OWNER_EDIT_STATUSES)})",
        name="ck_owner_edit_drafts_status_valid",
    ),
)


concept_candidates = Table(
    "concept_candidates",
    metadata,
    Column("candidate_id", String, primary_key=True),
    Column("store_id", String, nullable=False, index=True),
    Column("concept_text", Text, nullable=False),
    Column("tags", JSON, default=list),
    Column("source", String, nullable=False, default="manual"),
    Column("status", String, nullable=False, default="pending"),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("scored_at", DateTime(timezone=True)),
    Column("metadata", JSON, default=dict),
    _embedding_col(),
    CheckConstraint(
        f"source IN ({_quoted(CONCEPT_SOURCES)})",
        name="ck_concept_candidates_source_valid",
    ),
    CheckConstraint(
        f"status IN ({_quoted(CONCEPT_STATUSES)})",
        name="ck_concept_candidates_status_valid",
    ),
)

concept_scores = Table(
    "concept_scores",
    metadata,
    Column("score_id", String, primary_key=True),
    Column(
        "candidate_id",
        String,
        ForeignKey("concept_candidates.candidate_id"),
        nullable=False,
        index=True,
    ),
    Column("scored_by", String, nullable=False),
    Column("score", Float, nullable=False),
    Column("confidence", Float, nullable=False),
    Column("rationale", Text, nullable=False),
    Column("tags_suggested", JSON, default=list),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
)

product_profiles = Table(
    "product_profiles",
    metadata,
    Column("profile_id", String, primary_key=True),
    Column("concept_id", String, nullable=False, index=True),
    Column("store_id", String, nullable=False),
    Column("title", String),
    Column("description", Text),
    Column("tags", JSON, default=list),
    Column("product_type", String),
    Column("price_usd", Float),
    Column("cost_usd", Float),
    Column("marketplace_fees_pct", Float, default=0.065),
    Column("fulfillment_cost_usd", Float, default=0.0),
    Column("shipping_cost_usd", Float, default=0.0),
    Column("margin_usd", Float),
    Column("margin_pct", Float),
    Column("min_margin_pass", Boolean),
    Column("sku", String),
    Column("marketplace", String),
    Column("taxonomy_id", Integer),
    Column("shipping_profile_id", Integer),
    Column("blueprint_id", Integer),
    Column("print_provider_id", Integer),
    Column("variant_ids", JSON, default=list),
    Column("print_area_placeholder", String),
    Column("asset_url", String),
    Column("mockup_urls", JSON, default=list),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), onupdate=func.now()),
    Column("metadata", JSON, default=dict),
)


def make_engine(database_url: str):
    return create_async_engine(database_url, echo=False, pool_pre_ping=True)


def make_session_factory(engine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
