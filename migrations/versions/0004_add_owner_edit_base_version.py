"""add owner edit base version

Revision ID: 0004_add_owner_edit_base_version
Revises: 0003_add_owner_edit_drafts
Create Date: 2026-05-04

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0004_add_owner_edit_base_version"
down_revision: Union[str, Sequence[str], None] = "0003_add_owner_edit_drafts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "owner_edit_drafts",
        sa.Column("base_design_version_id", sa.String(), nullable=True),
    )
    op.execute(
        "UPDATE owner_edit_drafts "
        "SET base_design_version_id = '' "
        "WHERE base_design_version_id IS NULL"
    )
    op.alter_column(
        "owner_edit_drafts",
        "base_design_version_id",
        existing_type=sa.String(),
        nullable=False,
    )


def downgrade() -> None:
    op.drop_column("owner_edit_drafts", "base_design_version_id")
