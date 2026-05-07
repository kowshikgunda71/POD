import hashlib
import json

import boto3
import structlog
from datetime import datetime, timezone
from typing import Literal
from sqlalchemy.dialects.postgresql import insert as pg_insert

from pod.contracts.evidence import (
    EvidenceBundle,
    ApprovalRecord,
    PolicyDecision,
    BundleTimestamps,
)
from pod.db import evidence_bundles
from pod.evidence.fetch import safe_fetch_bytes

log = structlog.get_logger()


async def _sha256_url(url: str) -> str:
    try:
        content, _content_type = await safe_fetch_bytes(
            url,
            max_bytes=25_000_000,
            allowed_content_types=("image/png", "image/jpeg", "image/webp"),
        )
        return hashlib.sha256(content).hexdigest()
    except Exception as exc:
        log.warning("evidence.asset_hash.failed", url=url, error=str(exc))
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


async def persist_bundle(bundle: EvidenceBundle, session) -> None:
    if session is None:
        raise RuntimeError("database session required to persist evidence bundle")

    payload = json.loads(bundle.model_dump_json())
    stmt = pg_insert(evidence_bundles).values(
        evidence_bundle_id=bundle.evidence_bundle_id,
        concept_id=bundle.concept_id,
        store_id=bundle.store_id,
        listing_id=bundle.listing_id,
        marketplace=bundle.marketplace,
        bundle_hash=bundle.bundle_hash,
        r2_key=bundle.r2_key,
        created_at=bundle.created_at,
        payload=payload,
    )
    await session.execute(stmt)
    await session.commit()
    log.info(
        "evidence.bundle.persisted",
        concept_id=bundle.concept_id,
        evidence_bundle_id=bundle.evidence_bundle_id,
    )


async def upload_bundle_to_r2(bundle: EvidenceBundle, settings) -> None:
    if (
        not settings.r2_endpoint_url
        or not settings.r2_access_key_id
        or not settings.r2_secret_access_key
        or not settings.r2_bucket
    ):
        raise RuntimeError("R2 credentials required to persist evidence artifact")

    key = bundle.r2_key.removeprefix("cf-r2://")
    body = bundle.model_dump_json().encode()

    def _upload_and_verify() -> None:
        s3 = boto3.client(
            "s3",
            endpoint_url=settings.r2_endpoint_url,
            aws_access_key_id=settings.r2_access_key_id,
            aws_secret_access_key=settings.r2_secret_access_key,
            region_name="auto",
        )
        s3.put_object(
            Bucket=settings.r2_bucket,
            Key=key,
            Body=body,
            ContentType="application/json",
        )
        fetched = s3.get_object(Bucket=settings.r2_bucket, Key=key)["Body"].read()
        if hashlib.sha256(fetched).hexdigest() != hashlib.sha256(body).hexdigest():
            raise RuntimeError("R2 evidence readback hash mismatch")

    import asyncio

    await asyncio.to_thread(_upload_and_verify)
    log.info(
        "evidence.bundle.r2_persisted",
        concept_id=bundle.concept_id,
        r2_key=bundle.r2_key,
    )
