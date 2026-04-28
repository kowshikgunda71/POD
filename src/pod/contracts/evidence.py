from pydantic import BaseModel, Field
from datetime import datetime, timezone
from typing import Literal
from ulid import ULID


class ApprovalRecord(BaseModel):
    approval_id: str
    decided_by: str
    decision: Literal["approve", "reject", "block"]
    decided_at: datetime


class PolicyDecision(BaseModel):
    decision: Literal["pass", "fail", "review"]
    rationale: str
    checked_rules: list[str]


class BundleTimestamps(BaseModel):
    concept_created: datetime
    design_rendered: datetime
    approved: datetime
    published: datetime


class EvidenceBundle(BaseModel):
    evidence_bundle_id: str = Field(default_factory=lambda: str(ULID()))
    concept_id: str
    store_id: str
    listing_id: str
    marketplace: Literal["etsy", "printify"]
    approval_chain: list[ApprovalRecord]
    asset_hashes: dict[str, str]
    policy_decision: PolicyDecision
    hermes_audit_refs: list[str]
    timestamps: BundleTimestamps
    bundle_hash: str
    r2_key: str
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
