import hashlib
import httpx
import structlog
from datetime import datetime, timezone
from typing import Literal
from pod.contracts.evidence import (
    EvidenceBundle,
    ApprovalRecord,
    PolicyDecision,
    BundleTimestamps,
)

log = structlog.get_logger()


async def _sha256_url(url: str) -> str:
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            r = await client.get(url)
            return hashlib.sha256(r.content).hexdigest()
        except Exception:
            return "unavailable"


async def build_bundle(
    concept_id: str,
    store_id: str,
    listing_id: str,
    marketplace: Literal["etsy", "printify", "shopify"],
    approval_chain: list[ApprovalRecord],
    asset_urls: list[str],
    policy_decision: PolicyDecision,
    hermes_audit_refs: list[str],
    timestamps: BundleTimestamps,
) -> EvidenceBundle:
    asset_hashes = {url: await _sha256_url(url) for url in asset_urls}

    bundle = EvidenceBundle(
        concept_id=concept_id,
        store_id=store_id,
        listing_id=listing_id,
        marketplace=marketplace,
        approval_chain=approval_chain,
        asset_hashes=asset_hashes,
        policy_decision=policy_decision,
        hermes_audit_refs=hermes_audit_refs,
        timestamps=timestamps,
        bundle_hash="",
        r2_key=f"cf-r2://evidence/{store_id}/{concept_id}.json",
        created_at=datetime.now(timezone.utc),
    )

    canonical = bundle.model_dump_json(exclude={"bundle_hash"})
    bundle = bundle.model_copy(
        update={"bundle_hash": hashlib.sha256(canonical.encode()).hexdigest()}
    )

    log.info(
        "evidence.bundle.built", concept_id=concept_id, bundle_hash=bundle.bundle_hash
    )
    return bundle
