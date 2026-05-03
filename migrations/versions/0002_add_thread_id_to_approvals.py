"""add thread_id to approvals

Revision ID: 0002_add_thread_id_to_approvals
Revises: 0001_initial_schema
Create Date: 2026-05-03

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0002_add_thread_id_to_approvals"
down_revision: Union[str, Sequence[str], None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("approvals", sa.Column("thread_id", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("approvals", "thread_id")
