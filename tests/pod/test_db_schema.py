import importlib.util
from pathlib import Path
from typing import get_args

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

from pod.db import (
    LISTING_STATES,
    approvals,
    listings,
    owner_edit_drafts,
    workflow_resume_outbox,
)
from pod.workflows.state import ListingStateValue


LATEST_LISTING_STATE_MIGRATION_PATH = (
    Path(__file__).parents[2]
    / "migrations/versions/0008_add_needs_edits_listing_state.py"
)
PREVIOUS_LISTING_STATE_MIGRATION_PATH = (
    Path(__file__).parents[2]
    / "migrations/versions/0007_expand_listing_state_constraint.py"
)


def _load_migration(path: Path, module_name: str):
    spec = importlib.util.spec_from_file_location(
        module_name,
        path,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _constraint_names(table, constraint_type):
    return {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, constraint_type)
    }


def test_listing_state_is_schema_constrained():
    assert "ck_listings_state_valid" in _constraint_names(listings, CheckConstraint)


def test_listing_state_allowlists_do_not_drift():
    workflow_states = set(get_args(ListingStateValue))
    latest_migration = _load_migration(
        LATEST_LISTING_STATE_MIGRATION_PATH,
        "migration_0008_add_needs_edits_listing_state",
    )
    previous_migration = _load_migration(
        PREVIOUS_LISTING_STATE_MIGRATION_PATH,
        "migration_0007_expand_listing_state_constraint",
    )
    migration_states = set(latest_migration.LISTING_STATES)
    runtime_states = set(LISTING_STATES)

    assert runtime_states == workflow_states
    assert migration_states == runtime_states
    assert set(latest_migration.OLD_LISTING_STATES) == set(
        previous_migration.LISTING_STATES
    )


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
