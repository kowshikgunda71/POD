from sqlalchemy import (
    MetaData,
    Table,
    Column,
    String,
    Float,
    Integer,
    Boolean,
    DateTime,
    JSON,
    func,
)
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

metadata = MetaData()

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
    Column("design_version_id", String, nullable=False),
    Column("thread_id", String),
    Column("decision", String),
    Column("decided_by", String),
    Column("requested_at", DateTime(timezone=True), server_default=func.now()),
    Column("decided_at", DateTime(timezone=True)),
)

owner_edit_drafts = Table(
    "owner_edit_drafts",
    metadata,
    Column("draft_id", String, primary_key=True),
    Column("concept_id", String, nullable=False, index=True),
    Column("approval_id", String, nullable=False),
    Column("base_listing_id", String, nullable=False),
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
)


def make_engine(database_url: str):
    return create_async_engine(database_url, echo=False, pool_pre_ping=True)


def make_session_factory(engine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
