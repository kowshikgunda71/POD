"""add product_profiles table

Revision ID: 0010_add_product_profiles
Revises: 0009_add_concept_tables_pgvector
Create Date: 2026-05-15

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010_add_product_profiles"
down_revision: Union[str, Sequence[str], None] = "0009_add_concept_tables_pgvector"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "product_profiles",
        sa.Column("profile_id", sa.String, primary_key=True),
        sa.Column("concept_id", sa.String, nullable=False),
        sa.Column("store_id", sa.String, nullable=False),
        sa.Column("title", sa.String, nullable=True),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("tags", sa.JSON, nullable=True),
        sa.Column("product_type", sa.String, nullable=True),
        sa.Column("price_usd", sa.Float, nullable=True),
        sa.Column("cost_usd", sa.Float, nullable=True),
        sa.Column("marketplace_fees_pct", sa.Float, server_default="0.065"),
        sa.Column("fulfillment_cost_usd", sa.Float, server_default="0.0"),
        sa.Column("shipping_cost_usd", sa.Float, server_default="0.0"),
        sa.Column("margin_usd", sa.Float, nullable=True),
        sa.Column("margin_pct", sa.Float, nullable=True),
        sa.Column("min_margin_pass", sa.Boolean, nullable=True),
        sa.Column("sku", sa.String, nullable=True),
        sa.Column("marketplace", sa.String, nullable=True),
        sa.Column("taxonomy_id", sa.Integer, nullable=True),
        sa.Column("shipping_profile_id", sa.Integer, nullable=True),
        sa.Column("blueprint_id", sa.Integer, nullable=True),
        sa.Column("print_provider_id", sa.Integer, nullable=True),
        sa.Column("variant_ids", sa.JSON, nullable=True),
        sa.Column("print_area_placeholder", sa.String, nullable=True),
        sa.Column("asset_url", sa.String, nullable=True),
        sa.Column("mockup_urls", sa.JSON, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata", sa.JSON, nullable=True),
    )
    op.create_index(
        "ix_product_profiles_concept_id", "product_profiles", ["concept_id"]
    )
    op.create_index(
        "ix_product_profiles_store_id", "product_profiles", ["store_id"]
    )


def downgrade() -> None:
    op.drop_table("product_profiles")
