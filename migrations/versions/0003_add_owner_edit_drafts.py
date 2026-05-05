"""add owner edit drafts

Revision ID: 0003_add_owner_edit_drafts
Revises: 0002_add_thread_id_to_approvals
Create Date: 2026-05-04

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0003_add_owner_edit_drafts"
down_revision: Union[str, Sequence[str], None] = "0002_add_thread_id_to_approvals"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "owner_edit_drafts",
        sa.Column("draft_id", sa.String(), primary_key=True),
        sa.Column("concept_id", sa.String(), nullable=False),
        sa.Column("approval_id", sa.String(), nullable=False),
        sa.Column("base_listing_id", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("requested_by", sa.String(), nullable=False),
        sa.Column("edit_intent", sa.String(), nullable=False),
        sa.Column("manual_patch", sa.JSON()),
        sa.Column("agent_patch", sa.JSON()),
        sa.Column("merged_metadata", sa.JSON(), nullable=False),
        sa.Column("diff", sa.JSON()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
    )
    op.create_index(
        "ix_owner_edit_drafts_concept_id",
        "owner_edit_drafts",
        ["concept_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_owner_edit_drafts_concept_id", table_name="owner_edit_drafts")
    op.drop_table("owner_edit_drafts")
