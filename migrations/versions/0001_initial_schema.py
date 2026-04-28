"""initial schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-04-28

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0001_initial_schema"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "listings",
        sa.Column("listing_id", sa.String(), primary_key=True),
        sa.Column("concept_id", sa.String(), nullable=False),
        sa.Column("store_id", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.Column("metadata", sa.JSON()),
    )
    op.create_index("ix_listings_concept_id", "listings", ["concept_id"])

    op.create_table(
        "hermes_tool_calls",
        sa.Column("audit_id", sa.String(), primary_key=True),
        sa.Column("correlation_id", sa.String(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("store_id", sa.String()),
        sa.Column("model_used", sa.String(), nullable=False),
        sa.Column("tools_offered", sa.JSON()),
        sa.Column("tools_called", sa.JSON()),
        sa.Column("tools_succeeded", sa.JSON()),
        sa.Column("tools_failed", sa.JSON()),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("escalation_recommended", sa.Boolean(), nullable=False),
        sa.Column("escalation_target", sa.String()),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reasoning_summary_hash", sa.String(), nullable=False),
    )
    op.create_index(
        "ix_hermes_tool_calls_correlation_id",
        "hermes_tool_calls",
        ["correlation_id"],
    )

    op.create_table(
        "evidence_bundles",
        sa.Column("evidence_bundle_id", sa.String(), primary_key=True),
        sa.Column("concept_id", sa.String(), nullable=False),
        sa.Column("store_id", sa.String(), nullable=False),
        sa.Column("listing_id", sa.String(), nullable=False),
        sa.Column("marketplace", sa.String(), nullable=False),
        sa.Column("bundle_hash", sa.String(), nullable=False),
        sa.Column("r2_key", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    op.create_index("ix_evidence_bundles_concept_id", "evidence_bundles", ["concept_id"])

    op.create_table(
        "approvals",
        sa.Column("approval_id", sa.String(), primary_key=True),
        sa.Column("concept_id", sa.String(), nullable=False),
        sa.Column("design_version_id", sa.String(), nullable=False),
        sa.Column("decision", sa.String()),
        sa.Column("decided_by", sa.String()),
        sa.Column("requested_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_approvals_concept_id", "approvals", ["concept_id"])


def downgrade() -> None:
    op.drop_index("ix_approvals_concept_id", table_name="approvals")
    op.drop_table("approvals")
    op.drop_index("ix_evidence_bundles_concept_id", table_name="evidence_bundles")
    op.drop_table("evidence_bundles")
    op.drop_index("ix_hermes_tool_calls_correlation_id", table_name="hermes_tool_calls")
    op.drop_table("hermes_tool_calls")
    op.drop_index("ix_listings_concept_id", table_name="listings")
    op.drop_table("listings")
