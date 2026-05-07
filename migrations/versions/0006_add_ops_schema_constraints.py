"""add ops schema constraints

Revision ID: 0006_add_ops_schema_constraints
Revises: 0005_add_approval_resume_outbox
Create Date: 2026-05-07

"""

from typing import Sequence, Union

from alembic import op


revision: str = "0006_add_ops_schema_constraints"
down_revision: Union[str, Sequence[str], None] = "0005_add_approval_resume_outbox"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


LISTING_STATES = (
    "concept_ingested",
    "research_complete",
    "design_spec_ready",
    "design_rendered",
    "seo_complete",
    "policy_checked",
    "audit_complete",
    "approval_requested",
    "approved",
    "published",
    "rejected",
    "blocked",
    "dead_letter",
)
APPROVAL_DECISIONS = ("approve", "reject", "block")
OWNER_EDIT_STATUSES = ("draft", "submitted", "superseded")
WORKFLOW_RESUME_OUTBOX_STATUSES = ("pending", "in_progress", "succeeded", "failed")


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    op.create_check_constraint(
        "ck_listings_state_valid",
        "listings",
        f"state IN ({_quoted(LISTING_STATES)})",
    )
    op.create_check_constraint(
        "ck_approvals_decision_valid",
        "approvals",
        f"decision IS NULL OR decision IN ({_quoted(APPROVAL_DECISIONS)})",
    )
    op.create_unique_constraint(
        "uq_approvals_concept_design_version",
        "approvals",
        ["concept_id", "design_version_id"],
    )
    op.create_check_constraint(
        "ck_owner_edit_drafts_status_valid",
        "owner_edit_drafts",
        f"status IN ({_quoted(OWNER_EDIT_STATUSES)})",
    )
    op.create_check_constraint(
        "ck_workflow_resume_outbox_decision_valid",
        "workflow_resume_outbox",
        f"decision IN ({_quoted(APPROVAL_DECISIONS)})",
    )
    op.create_check_constraint(
        "ck_workflow_resume_outbox_status_valid",
        "workflow_resume_outbox",
        f"status IN ({_quoted(WORKFLOW_RESUME_OUTBOX_STATUSES)})",
    )
    op.create_foreign_key(
        "fk_workflow_resume_outbox_approval_id",
        "workflow_resume_outbox",
        "approvals",
        ["approval_id"],
        ["approval_id"],
    )
    op.create_foreign_key(
        "fk_owner_edit_drafts_approval_id",
        "owner_edit_drafts",
        "approvals",
        ["approval_id"],
        ["approval_id"],
    )
    op.create_foreign_key(
        "fk_owner_edit_drafts_base_listing_id",
        "owner_edit_drafts",
        "listings",
        ["base_listing_id"],
        ["listing_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_workflow_resume_outbox_approval_id",
        "workflow_resume_outbox",
        type_="foreignkey",
    )
    op.drop_constraint(
        "ck_workflow_resume_outbox_status_valid",
        "workflow_resume_outbox",
        type_="check",
    )
    op.drop_constraint(
        "ck_workflow_resume_outbox_decision_valid",
        "workflow_resume_outbox",
        type_="check",
    )
    op.drop_constraint(
        "fk_owner_edit_drafts_base_listing_id",
        "owner_edit_drafts",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_owner_edit_drafts_approval_id",
        "owner_edit_drafts",
        type_="foreignkey",
    )
    op.drop_constraint(
        "ck_owner_edit_drafts_status_valid",
        "owner_edit_drafts",
        type_="check",
    )
    op.drop_constraint(
        "uq_approvals_concept_design_version",
        "approvals",
        type_="unique",
    )
    op.drop_constraint("ck_approvals_decision_valid", "approvals", type_="check")
    op.drop_constraint("ck_listings_state_valid", "listings", type_="check")
