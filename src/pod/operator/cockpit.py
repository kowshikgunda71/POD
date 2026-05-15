"""Operator cockpit v0 — Daisy's single-pane view for approvals, recovery, and launch readiness."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from pod.config import Settings
from pod.db import (
    approvals,
    concept_candidates,
    evidence_bundles,
    listings,
    make_engine,
    make_session_factory,
    owner_edit_drafts,
    workflow_resume_outbox,
)

router = APIRouter(prefix="/cockpit", tags=["cockpit"])

_RECOVERY_STATES = (
    "publish_recovery_required",
    "dead_letter",
)
_OPERATOR_INBOX_STATES = (
    "approval_requested",
    "needs_edits",
    "snoozed",
)


def _get_settings() -> Settings:
    return Settings()  # pyright: ignore[reportCallIssue]


async def _get_db_session(
    settings: Settings = Depends(_get_settings),
) -> AsyncIterator[Any]:
    engine = make_engine(settings.database_url)
    session_factory = make_session_factory(engine)
    async with session_factory() as session:
        try:
            yield session
        finally:
            await engine.dispose()


@router.get("/approvals")
async def cockpit_approvals(
    store_id: str = Query(..., description="Filter by store ID"),
    limit: int = Query(default=30, ge=1, le=100),
    db_session: Any = Depends(_get_db_session),
) -> dict:
    """Pending approvals + needs_edits + snoozed for Daisy's inbox."""
    result = await db_session.execute(
        select(approvals, listings.c.state, listings.c.metadata)
        .join(listings, listings.c.concept_id == approvals.c.concept_id, isouter=True)
        .where(listings.c.store_id == store_id)
        .where(listings.c.state.in_(_OPERATOR_INBOX_STATES))
        .order_by(approvals.c.requested_at.asc())
        .limit(limit)
    )
    rows = result.mappings().all()
    items = []
    for row in rows:
        r = dict(row)
        metadata = r.get("metadata") or {}
        items.append(
            {
                "concept_id": r.get("concept_id"),
                "approval_id": r.get("approval_id"),
                "listing_state": r.get("state"),
                "decision": r.get("decision"),
                "requested_at": r.get("requested_at"),
                "decided_at": r.get("decided_at"),
                "preview_url": (
                    metadata.get("rendered_asset_url")
                    if isinstance(metadata, dict)
                    else None
                ),
                "title": (
                    (metadata.get("seo_data") or {}).get("title")
                    or (metadata.get("concept_data") or {}).get("title")
                    if isinstance(metadata, dict)
                    else None
                ),
                "needs_edits": metadata.get("needs_edits")
                if isinstance(metadata, dict)
                else None,
                "snoozed": metadata.get("snoozed")
                if isinstance(metadata, dict)
                else None,
            }
        )
    return {"inbox": items, "total": len(items), "store_id": store_id}


@router.get("/recovery")
async def cockpit_recovery(
    store_id: str = Query(...),
    limit: int = Query(default=20, ge=1, le=100),
    db_session: Any = Depends(_get_db_session),
) -> dict:
    """Listings in publish_recovery_required or dead_letter states."""
    rows = (
        (
            await db_session.execute(
                select(listings)
                .where(listings.c.store_id == store_id)
                .where(listings.c.state.in_(_RECOVERY_STATES))
                .order_by(listings.c.updated_at.desc())
                .limit(limit)
            )
        )
        .mappings()
        .all()
    )

    items = []
    for row in rows:
        r = dict(row)
        metadata = r.get("metadata") or {}
        items.append(
            {
                "listing_id": r.get("listing_id"),
                "concept_id": r.get("concept_id"),
                "state": r.get("state"),
                "updated_at": r.get("updated_at"),
                "marketplace_listing_id": metadata.get("marketplace_listing_id")
                if isinstance(metadata, dict)
                else None,
                "publish_idempotency_key": metadata.get("publish_idempotency_key")
                if isinstance(metadata, dict)
                else None,
                "evidence_error": metadata.get("evidence_error")
                if isinstance(metadata, dict)
                else None,
                "error": metadata.get("error") if isinstance(metadata, dict) else None,
            }
        )
    return {"recovery_listings": items, "total": len(items), "store_id": store_id}


@router.get("/resume-failures")
async def cockpit_resume_failures(
    limit: int = Query(default=20, ge=1, le=100),
    db_session: Any = Depends(_get_db_session),
) -> dict:
    """Workflow resume outbox rows that failed (need manual retry or investigation)."""
    rows = (
        (
            await db_session.execute(
                select(workflow_resume_outbox)
                .where(workflow_resume_outbox.c.status == "failed")
                .order_by(workflow_resume_outbox.c.updated_at.desc())
                .limit(limit)
            )
        )
        .mappings()
        .all()
    )
    items = [dict(r) for r in rows]
    return {"resume_failures": items, "total": len(items)}


@router.get("/evidence")
async def cockpit_evidence(
    store_id: str = Query(...),
    limit: int = Query(default=20, ge=1, le=100),
    db_session: Any = Depends(_get_db_session),
) -> dict:
    """Recent evidence bundles for published listings."""
    rows = (
        (
            await db_session.execute(
                select(evidence_bundles)
                .where(evidence_bundles.c.store_id == store_id)
                .order_by(evidence_bundles.c.created_at.desc())
                .limit(limit)
            )
        )
        .mappings()
        .all()
    )
    items = []
    for row in rows:
        r = dict(row)
        items.append(
            {
                "evidence_bundle_id": r.get("evidence_bundle_id"),
                "concept_id": r.get("concept_id"),
                "listing_id": r.get("listing_id"),
                "marketplace": r.get("marketplace"),
                "bundle_hash": r.get("bundle_hash"),
                "r2_key": r.get("r2_key"),
                "created_at": r.get("created_at"),
            }
        )
    return {"evidence_bundles": items, "total": len(items), "store_id": store_id}


@router.get("/edit-drafts")
async def cockpit_edit_drafts(
    store_id: str = Query(...),
    limit: int = Query(default=20, ge=1, le=100),
    db_session: Any = Depends(_get_db_session),
) -> dict:
    """Owner edit drafts awaiting action (status=draft)."""
    rows = (
        (
            await db_session.execute(
                select(owner_edit_drafts, listings.c.store_id)
                .join(
                    listings,
                    listings.c.concept_id == owner_edit_drafts.c.concept_id,
                    isouter=True,
                )
                .where(listings.c.store_id == store_id)
                .where(owner_edit_drafts.c.status == "draft")
                .order_by(owner_edit_drafts.c.created_at.desc())
                .limit(limit)
            )
        )
        .mappings()
        .all()
    )
    items = []
    for row in rows:
        r = dict(row)
        items.append(
            {
                "draft_id": r.get("draft_id"),
                "concept_id": r.get("concept_id"),
                "edit_intent": r.get("edit_intent"),
                "requested_by": r.get("requested_by"),
                "created_at": r.get("created_at"),
                "diff_keys": list((r.get("diff") or {}).keys()),
            }
        )
    return {"edit_drafts": items, "total": len(items), "store_id": store_id}


@router.get("/concepts")
async def cockpit_concepts(
    store_id: str = Query(...),
    status: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    db_session: Any = Depends(_get_db_session),
) -> dict:
    """Concept candidates inbox for batch scoring and concept selection."""
    q = (
        select(concept_candidates)
        .where(concept_candidates.c.store_id == store_id)
        .order_by(concept_candidates.c.created_at.desc())
        .limit(limit)
    )
    if status:
        q = q.where(concept_candidates.c.status == status)
    rows = (await db_session.execute(q)).mappings().all()
    items = []
    for row in rows:
        r = dict(row)
        r.pop("embedding", None)  # exclude raw vector from response
        items.append(r)
    return {"concepts": items, "total": len(items), "store_id": store_id}


@router.get("/launch-checklist")
async def cockpit_launch_checklist(
    settings: Settings = Depends(_get_settings),
) -> dict:
    """Launch readiness checklist — checks services, credentials, infra."""
    checks: list[dict] = []

    def _check(name: str, passed: bool, detail: str = "") -> dict:
        return {"name": name, "passed": passed, "detail": detail}

    # Token security
    token = settings.internal_api_token
    insecure_tokens = {"changeme", "change_me_in_production", "docker-local-token", ""}
    checks.append(_check("internal_token_secure", token not in insecure_tokens))

    # Credentials
    checks.append(
        _check(
            "anthropic_api_key",
            bool(
                settings.anthropic_api_key
                and settings.anthropic_api_key not in ("", "docker-local-placeholder")
            ),
        )
    )
    checks.append(_check("telegram_bot_token", bool(settings.telegram_bot_token)))
    checks.append(
        _check(
            "r2_configured",
            bool(settings.r2_endpoint_url and settings.r2_access_key_id),
        )
    )
    checks.append(_check("r2_public_base_url", bool(settings.r2_public_base_url)))

    # Marketplace
    mp = settings.store_marketplace
    if mp == "etsy":
        checks.append(_check("etsy_access_token", bool(settings.etsy_access_token)))
        checks.append(_check("etsy_shop_id", bool(settings.etsy_shop_id)))
        checks.append(_check("etsy_taxonomy_id", settings.etsy_taxonomy_id != 0))
        checks.append(
            _check("etsy_shipping_profile_id", settings.etsy_shipping_profile_id != 0)
        )
    elif mp == "printify":
        checks.append(_check("printify_api_key", bool(settings.printify_api_key)))
        checks.append(_check("printify_shop_id", bool(settings.printify_shop_id)))
        checks.append(
            _check(
                "printify_blueprint_id",
                settings.printify_blueprint_id != 3,
                "default 3 is placeholder",
            )
        )
        checks.append(
            _check("printify_variant_ids", bool(settings.printify_variant_ids))
        )
    elif mp == "shopify":
        checks.append(
            _check("shopify_store_domain", bool(settings.shopify_store_domain))
        )
        checks.append(
            _check("shopify_access_token", bool(settings.shopify_access_token))
        )
        checks.append(
            _check("shopify_publication_ids", bool(settings.shopify_publication_ids))
        )

    # Runtime mode
    checks.append(
        _check(
            "runtime_mode",
            settings.runtime_mode in ("dry_run", "production"),
            f"current: {settings.runtime_mode}",
        )
    )

    # Service reachability
    for name, url in [
        ("approval_api_ready", f"{settings.approval_api_url}/ready"),
        ("workflow_runner_ready", f"{settings.workflow_runner_api_url}/ready"),
    ]:
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                r = await client.get(url)
                checks.append(_check(name, r.status_code == 200))
        except Exception:
            checks.append(_check(name, False, "unreachable"))

    passed = sum(1 for c in checks if c["passed"])
    failed = [c["name"] for c in checks if not c["passed"]]
    return {
        "total": len(checks),
        "passed": passed,
        "failed_count": len(failed),
        "failed_checks": failed,
        "checklist": checks,
        "launch_ready": len(failed) == 0,
    }
