"""add snoozed listing state

Revision ID: 0011_add_snoozed_listing_state
Revises: 0010_add_product_profiles
Create Date: 2026-05-15

"""

from typing import Sequence, Union

from alembic import op

revision: str = "0011_add_snoozed_listing_state"
down_revision: Union[str, Sequence[str], None] = "0010_add_product_profiles"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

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

OLD_LISTING_STATES = (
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
    "approved",
    "published",
    "mock_published",
    "dry_run_published",
    "publish_recovery_required",
    "rejected",
    "blocked",
    "dead_letter",
)


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _replace_listing_state_constraint(values: tuple[str, ...]) -> None:
    op.drop_constraint("ck_listings_state_valid", "listings", type_="check")
    op.create_check_constraint(
        "ck_listings_state_valid",
        "listings",
        f"state IN ({_quoted(values)})",
    )


def upgrade() -> None:
    _replace_listing_state_constraint(LISTING_STATES)


def downgrade() -> None:
    _replace_listing_state_constraint(OLD_LISTING_STATES)
