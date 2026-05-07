"""add approval listing identity and workflow resume outbox

Revision ID: 0005_add_approval_resume_outbox
Revises: 0004_add_owner_edit_base_version
Create Date: 2026-05-07

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0005_add_approval_resume_outbox"
down_revision: Union[str, Sequence[str], None] = "0004_add_owner_edit_base_version"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("approvals", sa.Column("listing_id", sa.String(), nullable=True))
    op.create_table(
        "workflow_resume_outbox",
        sa.Column("outbox_id", sa.String(), primary_key=True),
        sa.Column("approval_id", sa.String(), nullable=False),
        sa.Column("concept_id", sa.String(), nullable=False),
        sa.Column("thread_id", sa.String(), nullable=False),
        sa.Column("decision", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_workflow_resume_outbox_approval_id",
        "workflow_resume_outbox",
        ["approval_id"],
    )
    op.create_index(
        "ix_workflow_resume_outbox_concept_id",
        "workflow_resume_outbox",
        ["concept_id"],
    )
    op.create_index(
        "ix_workflow_resume_outbox_thread_id",
        "workflow_resume_outbox",
        ["thread_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_workflow_resume_outbox_thread_id", table_name="workflow_resume_outbox")
    op.drop_index("ix_workflow_resume_outbox_concept_id", table_name="workflow_resume_outbox")
    op.drop_index("ix_workflow_resume_outbox_approval_id", table_name="workflow_resume_outbox")
    op.drop_table("workflow_resume_outbox")
    op.drop_column("approvals", "listing_id")
