from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

from pod.db import approvals, listings, owner_edit_drafts, workflow_resume_outbox


def _constraint_names(table, constraint_type):
    return {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, constraint_type)
    }


def test_listing_state_is_schema_constrained():
    assert "ck_listings_state_valid" in _constraint_names(listings, CheckConstraint)


def test_approval_decision_and_idempotency_are_schema_constrained():
    assert "ck_approvals_decision_valid" in _constraint_names(
        approvals, CheckConstraint
    )
    assert "uq_approvals_concept_design_version" in _constraint_names(
        approvals, UniqueConstraint
    )


def test_owner_edit_status_and_parent_rows_are_schema_constrained():
    assert "ck_owner_edit_drafts_status_valid" in _constraint_names(
        owner_edit_drafts, CheckConstraint
    )
    assert {"approvals", "listings"} == {
        next(iter(constraint.elements)).column.table.name
        for constraint in owner_edit_drafts.constraints
        if isinstance(constraint, ForeignKeyConstraint)
    }


def test_workflow_resume_outbox_is_schema_constrained():
    assert {
        "ck_workflow_resume_outbox_decision_valid",
        "ck_workflow_resume_outbox_status_valid",
    } <= _constraint_names(workflow_resume_outbox, CheckConstraint)
    assert {"approvals"} == {
        next(iter(constraint.elements)).column.table.name
        for constraint in workflow_resume_outbox.constraints
        if isinstance(constraint, ForeignKeyConstraint)
    }
