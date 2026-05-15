"""add concept_candidates and concept_scores with pgvector

Revision ID: 0009_add_concept_tables_pgvector
Revises: 0008_add_needs_edits_listing_state
Create Date: 2026-05-15

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009_add_concept_tables_pgvector"
down_revision: Union[str, Sequence[str], None] = "0008_add_needs_edits_listing_state"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONCEPT_SOURCES = ("daisy", "hermes", "manual", "batch")
CONCEPT_STATUSES = ("pending", "scored", "approved_for_listing", "rejected", "listed")


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "concept_candidates",
        sa.Column("candidate_id", sa.String, primary_key=True),
        sa.Column("store_id", sa.String, nullable=False, index=True),
        sa.Column("concept_text", sa.Text, nullable=False),
        sa.Column("tags", sa.JSON, nullable=True),
        sa.Column("source", sa.String, nullable=False, server_default="manual"),
        sa.Column("status", sa.String, nullable=False, server_default="pending"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
        ),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata", sa.JSON, nullable=True),
        sa.CheckConstraint(
            f"source IN ({_quoted(CONCEPT_SOURCES)})",
            name="ck_concept_candidates_source_valid",
        ),
        sa.CheckConstraint(
            f"status IN ({_quoted(CONCEPT_STATUSES)})",
            name="ck_concept_candidates_status_valid",
        ),
    )
    # Add vector column separately so it works even without pgvector extension
    # in environments where the extension was already created above.
    op.execute(
        "ALTER TABLE concept_candidates ADD COLUMN embedding vector(1536)"
    )
    op.create_index(
        "ix_concept_candidates_store_id", "concept_candidates", ["store_id"]
    )

    op.create_table(
        "concept_scores",
        sa.Column("score_id", sa.String, primary_key=True),
        sa.Column(
            "candidate_id",
            sa.String,
            sa.ForeignKey("concept_candidates.candidate_id"),
            nullable=False,
        ),
        sa.Column("scored_by", sa.String, nullable=False),
        sa.Column("score", sa.Float, nullable=False),
        sa.Column("confidence", sa.Float, nullable=False),
        sa.Column("rationale", sa.Text, nullable=False),
        sa.Column("tags_suggested", sa.JSON, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "ix_concept_scores_candidate_id", "concept_scores", ["candidate_id"]
    )


def downgrade() -> None:
    op.drop_table("concept_scores")
    op.drop_table("concept_candidates")
