from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any
import json
import uuid

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
import structlog

from pod.adapters.telegram import TelegramClient
from pod.config import Settings
from pod.db import (
    approvals,
    listings,
    make_engine,
    make_session_factory,
    owner_edit_drafts,
    workflow_resume_outbox,
)
from pod.observability.health import (
    check_database,
    internal_token_check,
    readiness,
    required_check,
)
from pod.observability.logging import install_request_logging
from pod.policy.engine import check_policy

app = FastAPI(title="POD Approval Surface")
install_request_logging(app, service_name="approval-api")
log = structlog.get_logger()


class ApprovalSendRequest(BaseModel):
    chat_id: int
    concept_id: str = Field(min_length=1)
    thread_id: str = ""
    listing_id: str | None = None
    design_preview_url: str = Field(min_length=1)
    design_version_id: str | None = None


class ApprovalCallbackRequest(BaseModel):
    callback_query_id: str = Field(min_length=1)
    data: str = Field(min_length=1)
    decided_by: str = Field(min_length=1)
    reason: str | None = None
    snooze_until: str | None = None


def get_settings() -> Settings:
    return Settings()  # pyright: ignore[reportCallIssue]


def get_telegram_client(settings: Settings = Depends(get_settings)) -> TelegramClient:
    return TelegramClient(bot_token=settings.telegram_bot_token)


async def get_db_session(
    settings: Settings = Depends(get_settings),
) -> AsyncIterator[Any]:
    if (
        getattr(app.state, "db_engine", None) is None
        or app.state.db_database_url != settings.database_url
    ):
        old_engine = getattr(app.state, "db_engine", None)
        if old_engine is not None:
            await old_engine.dispose()
        app.state.db_database_url = settings.database_url
        app.state.db_engine = make_engine(settings.database_url)
        app.state.db_session_factory = make_session_factory(app.state.db_engine)
    session_factory = app.state.db_session_factory
    async with session_factory() as session:
        yield session


@app.on_event("shutdown")
async def close_db_engine() -> None:
    engine = getattr(app.state, "db_engine", None)
    if engine is not None:
        await engine.dispose()
        app.state.db_engine = None


def _require_internal_token(
    x_token: str | None = Header(default=None, alias="X-Token"),
    settings: Settings = Depends(get_settings),
) -> None:
    if internal_token_check(settings.internal_api_token)["status"] != "ok":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="internal token is not securely configured",
        )
    if x_token != settings.internal_api_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid internal token",
        )


def _approval_id(concept_id: str) -> str:
    return f"approval:{concept_id}"


def _state_for_decision(decision: str) -> str:
    return {
        "approve": "approved",
        "reject": "rejected",
        "block": "blocked",
        "queue": "approval_requested",
        "needs_edits": "needs_edits",
        "snooze": "snoozed",
    }[decision]


TERMINAL_DECISIONS = {"approve", "reject", "block"}


def _row_dict(row: Any | None) -> dict:
    return dict(row or {})


def _metadata_from_listing(listing: dict) -> dict:
    metadata = listing.get("metadata") or {}
    return metadata if isinstance(metadata, dict) else {}


def _string_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list | tuple | set):
        return [str(item) for item in value if item]
    return []


def _money(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        return f"${float(value):.2f}"
    except (TypeError, ValueError):
        return str(value)


def _first_value(*values: Any) -> Any:
    for value in values:
        if value not in (None, "", [], {}):
            return value
    return None


def _evidence_readiness(metadata: dict, workflow_state: str | None) -> str:
    if metadata.get("evidence_bundle_id"):
        return "ready"
    if workflow_state == "publish_recovery_required":
        return "recovery_required"
    if workflow_state in {"published", "mock_published", "dry_run_published"}:
        return "missing_bundle"
    return "pending"


def _approval_publish_context_from_settings(
    settings: Settings, seo_data: dict | None = None
) -> dict[str, Any]:
    seo_data = seo_data or {}
    runtime_mode = settings.runtime_mode
    marketplace = settings.store_marketplace
    price = _first_value(seo_data.get("price"), 19.99)
    if runtime_mode == "production":
        if marketplace == "etsy":
            publish_effect = f"etsy_{settings.etsy_listing_state}"
        else:
            publish_effect = f"{marketplace}_live_publish"
    elif runtime_mode == "dry_run":
        publish_effect = "dry_run_published"
    else:
        publish_effect = "mock_published"
    return {
        "runtime_mode": runtime_mode,
        "marketplace": marketplace,
        "price": price,
        "publish_effect": publish_effect,
        "external_mutation": runtime_mode == "production",
        "etsy_listing_state": settings.etsy_listing_state
        if marketplace == "etsy"
        else None,
    }


def _review_packet(approval: dict, listing: dict | None) -> dict:
    listing = listing or {}
    metadata = _metadata_from_listing(listing)
    concept_data = metadata.get("concept_data") or {}
    design_spec = metadata.get("design_spec") or {}
    seo_data = metadata.get("seo_data") or {}
    policy_decision = metadata.get("policy_decision") or {}
    audit_result = metadata.get("audit_result") or {}

    title = _first_value(seo_data.get("title"), concept_data.get("title"))
    description = _first_value(
        seo_data.get("description"), concept_data.get("description")
    )
    tags = _string_list(seo_data.get("tags")) or _string_list(concept_data.get("tags"))
    preview_url = metadata.get("rendered_asset_url")
    workflow_state = listing.get("state")
    policy = policy_decision.get("decision")
    audit_readiness = audit_result.get("readiness")
    owner_edit_raw = metadata.get("owner_edit")
    owner_edit = owner_edit_raw if isinstance(owner_edit_raw, dict) else {}
    needs_edits_raw = metadata.get("needs_edits")
    needs_edits = needs_edits_raw if isinstance(needs_edits_raw, dict) else {}
    publish_context_raw = metadata.get("approval_publish_context")
    publish_context = (
        publish_context_raw if isinstance(publish_context_raw, dict) else {}
    )
    price = _first_value(
        seo_data.get("price"), design_spec.get("price"), publish_context.get("price")
    )
    marketplace_target = _first_value(
        metadata.get("marketplace"),
        metadata.get("store_marketplace"),
        design_spec.get("marketplace"),
        publish_context.get("marketplace"),
    )
    evidence_readiness = _evidence_readiness(metadata, workflow_state)

    risks: list[str] = []
    if not preview_url or preview_url == "pending":
        risks.append("missing_preview")
    if not title:
        risks.append("missing_title")
    if not tags:
        risks.append("missing_tags")
    if policy in {"fail", "review"}:
        risks.append(f"policy_{policy}")
    if audit_readiness and audit_readiness != "approve_ready":
        risks.append(f"audit_{audit_readiness}")
    if workflow_state == "dead_letter":
        risks.append("workflow_dead_letter")
    if evidence_readiness == "recovery_required":
        risks.append("evidence_recovery_required")

    if workflow_state == "dead_letter" or policy == "fail":
        recommended_action = "block"
        recommendation_rationale = "Blocking issue found before approval."
    elif workflow_state == "needs_edits":
        recommended_action = "needs_edits"
        recommendation_rationale = "Daisy requested edits before approval."
    elif risks:
        recommended_action = "needs_edits"
        recommendation_rationale = "Review warnings before approving."
    elif approval.get("decision") is None:
        recommended_action = "approve"
        recommendation_rationale = "No blocking risks found in the current packet."
    else:
        recommended_action = "decided"
        recommendation_rationale = "Approval already has a recorded decision."

    return {
        "concept_id": approval.get("concept_id") or listing.get("concept_id"),
        "workflow_state": workflow_state,
        "preview_url": preview_url,
        "listing_title": title,
        "seo_title": seo_data.get("title"),
        "description": description,
        "tags": tags,
        "product_type": design_spec.get("product_type"),
        "template_id": design_spec.get("template_id"),
        "price": price,
        "price_display": _money(price),
        "marketplace_target": marketplace_target,
        "policy_decision": policy,
        "policy_rationale": policy_decision.get("rationale"),
        "audit_readiness": audit_readiness,
        "audit_summary": audit_result.get("summary"),
        "blocking_issues": audit_result.get("blocking_issues") or [],
        "warnings": audit_result.get("warnings") or [],
        "evidence_readiness": evidence_readiness,
        "evidence_bundle_id": metadata.get("evidence_bundle_id"),
        "owner_edit": owner_edit,
        "owner_edit_diff": owner_edit.get("diff") or {},
        "owner_edit_questions": owner_edit.get("questions") or [],
        "needs_edits": needs_edits,
        "approval_publish_context": publish_context,
        "runtime_mode": publish_context.get("runtime_mode"),
        "publish_effect": publish_context.get("publish_effect"),
        "external_mutation": publish_context.get("external_mutation"),
        "risks": risks,
        "recommended_action": recommended_action,
        "recommended_action_label": {
            "approve": "Approve",
            "needs_edits": "Needs edits",
            "block": "Block",
            "decided": "Already decided",
        }.get(recommended_action, "Review"),
        "recommendation_rationale": recommendation_rationale,
    }


def _deep_merge(base: dict, patch: dict) -> dict:
    merged = dict(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _flatten(value: dict, prefix: str = "") -> dict[str, Any]:
    flattened: dict[str, Any] = {}
    for key, item in value.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(item, dict):
            flattened.update(_flatten(item, path))
        else:
            flattened[path] = item
    return flattened


def _metadata_diff(before: dict, after: dict) -> dict[str, dict[str, Any]]:
    before_flat = _flatten(before)
    after_flat = _flatten(after)
    diff = {}
    for key in sorted(before_flat.keys() | after_flat.keys()):
        old = before_flat.get(key)
        new = after_flat.get(key)
        if old != new:
            diff[key] = {"old": old, "new": new}
    return diff


def _raise_stale_edit_draft() -> None:
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="edit draft is stale; create a new draft from the latest approval packet",
    )


def _policy_and_audit_for_owner_edit(metadata: dict) -> tuple[dict, dict]:
    concept_data = metadata.get("concept_data") or {}
    design_spec = metadata.get("design_spec") or {}
    seo_data = metadata.get("seo_data") or {}
    content = " ".join(
        filter(
            None,
            [
                str(seo_data.get("title", "")),
                str(concept_data.get("title", "")),
                str(concept_data.get("description", "")),
                str(design_spec.get("product_type", "")),
            ],
        )
    )
    tags = (
        _string_list(concept_data.get("tags"))
        + _string_list(design_spec.get("tags"))
        + _string_list(seo_data.get("tags"))
    )
    result = check_policy(content, tags)
    policy_decision = {
        "decision": result.decision,
        "rationale": result.rationale,
        "checked_rules": result.checked_rules,
    }

    risks = []
    if not metadata.get("rendered_asset_url"):
        risks.append("missing_preview")
    if not (seo_data.get("title") or concept_data.get("title")):
        risks.append("missing_title")
    if not (seo_data.get("tags") or concept_data.get("tags")):
        risks.append("missing_tags")
    if result.decision == "fail":
        readiness = "block_recommended"
    elif result.decision == "review" or risks:
        readiness = "needs_owner_review"
    else:
        readiness = "approve_ready"

    return policy_decision, {
        "readiness": readiness,
        "summary": "Owner edit draft submitted; review revised approval packet.",
        "blocking_issues": risks if readiness == "block_recommended" else [],
        "warnings": risks if readiness != "block_recommended" else [],
    }


async def _agent_patch_for_owner_edit(
    *,
    concept_id: str,
    edit_intent: str,
    manual_patch: dict,
    base_metadata: dict,
    store_id: str,
) -> tuple[dict, dict]:
    try:
        from pod.contracts.hermes import HermesInput
        from pod.hermes.invoke import invoke

        prompt_context = json.dumps(
            {
                "concept_id": concept_id,
                "edit_intent": edit_intent,
                "manual_patch": manual_patch,
                "base_metadata": base_metadata,
            },
            default=str,
        )
        output = await invoke(
            HermesInput(
                role="operator_concierge",
                task_prompt=(
                    "Create a conservative owner-edit patch for this approval. "
                    "Return JSON with keys proposed_patch, questions, risk_notes. "
                    "Do not approve, publish, or mutate external systems.\n"
                    + prompt_context
                ),
                store_id=store_id,
                correlation_id=f"owner-edit:{concept_id}",
                skill_refs=["approval_concierge", "structured_output_enforcer"],
            )
        )
        result = output.result if isinstance(output.result, dict) else {}
        proposed_patch = result.get("proposed_patch")
        return proposed_patch if isinstance(proposed_patch, dict) else {}, {
            "status": "ok",
            "confidence_score": output.confidence_score,
            "questions": result.get("questions", []),
            "risk_notes": result.get("risk_notes", []),
        }
    except Exception as exc:
        log.warning(
            "owner_edit.agent_assist_failed",
            concept_id=concept_id,
            error=str(exc),
        )
        return {}, {"status": "failed", "error": str(exc)}


async def _approval_and_listing(concept_id: str, db_session: Any) -> tuple[dict, dict]:
    approval_row = (
        (
            await db_session.execute(
                select(approvals).where(approvals.c.concept_id == concept_id)
            )
        )
        .mappings()
        .first()
    )
    if approval_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="approval not found"
        )

    listing_row = (
        (
            await db_session.execute(
                select(listings).where(listings.c.concept_id == concept_id)
            )
        )
        .mappings()
        .first()
    )
    if listing_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="listing not found"
        )
    return _row_dict(approval_row), _row_dict(listing_row)


async def _listing_for_concept(concept_id: str, db_session: Any | None) -> dict | None:
    if db_session is None:
        return None
    try:
        result = await db_session.execute(
            select(listings).where(listings.c.concept_id == concept_id)
        )
        mappings = getattr(result, "mappings", None)
        if mappings is None:
            return None
        return _row_dict(mappings().first())
    except Exception as exc:
        log.warning(
            "approval.listing_context_fetch_failed",
            concept_id=concept_id,
            error=str(exc),
        )
        return None


async def _listing_for_approval_context(
    concept_id: str, listing_id: str | None, db_session: Any
) -> dict | None:
    if not listing_id:
        return None
    statement = select(listings).where(listings.c.concept_id == concept_id)
    statement = statement.where(listings.c.listing_id == listing_id)
    result = await db_session.execute(statement)
    mappings = getattr(result, "mappings", None)
    if mappings is None:
        return None
    return _row_dict(mappings().first())


def _labeled_columns(table, prefix: str):
    return [column.label(f"{prefix}{column.name}") for column in table.c]


def _unprefix_row(row: dict, prefix: str) -> dict:
    return {
        key.removeprefix(prefix): value
        for key, value in row.items()
        if key.startswith(prefix)
    }


def _approval_request_statement(
    approval_id: str,
    concept_id: str,
    design_version_id: str,
    thread_id: str = "",
    listing_id: str | None = None,
):
    statement = pg_insert(approvals).values(
        approval_id=approval_id,
        concept_id=concept_id,
        listing_id=listing_id,
        design_version_id=design_version_id,
        thread_id=thread_id,
        decision=None,
        decided_by=None,
    )
    return statement.on_conflict_do_update(
        index_elements=[approvals.c.approval_id],
        set_={
            "concept_id": concept_id,
            "listing_id": listing_id,
            "design_version_id": design_version_id,
            "thread_id": thread_id,
            "decision": None,
            "decided_by": None,
            "decided_at": None,
        },
    )


async def _rollback_if_possible(db_session: Any) -> None:
    rollback = getattr(db_session, "rollback", None)
    if rollback is not None:
        await rollback()


async def _get_approval_context_for_concept(
    concept_id: str, db_session: Any | None
) -> dict[str, str | None]:
    if db_session is None:
        return {}

    result = await db_session.execute(
        select(
            approvals.c.approval_id,
            approvals.c.concept_id,
            approvals.c.listing_id,
            approvals.c.design_version_id,
            approvals.c.thread_id,
            approvals.c.decision,
        )
        .where(approvals.c.concept_id == concept_id)
        .order_by(approvals.c.requested_at.desc())
    )
    mappings = getattr(result, "mappings", None)
    if mappings is None:
        return {}
    row = mappings().first()
    return dict(row or {})


async def _get_thread_id_for_concept(concept_id: str, db_session: Any | None) -> str:
    context = await _get_approval_context_for_concept(concept_id, db_session)
    return context.get("thread_id") or ""


async def _resume_workflow_after_decision(
    settings: Settings,
    outbox_id: str,
    thread_id: str,
    decision: str,
    db_session: Any | None = None,
    concept_id: str | None = None,
    listing_id: str | None = None,
) -> None:
    if decision not in TERMINAL_DECISIONS or not thread_id:
        return

    try:
        await _mark_resume_outbox_in_progress(db_session, outbox_id)
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{settings.workflow_runner_api_url}/workflows/listing/resume",
                json={
                    "thread_id": thread_id,
                    "decision": decision,
                    "concept_id": concept_id,
                    "listing_id": listing_id,
                },
                headers={"X-Token": settings.internal_api_token},
            )
            response.raise_for_status()
        await _mark_resume_outbox_succeeded(db_session, outbox_id)
    except Exception as exc:
        await _mark_resume_outbox_failed(db_session, outbox_id, str(exc))
        log.warning(
            "approval.callback.resume_failed",
            outbox_id=outbox_id,
            thread_id=thread_id,
            decision=decision,
            error=str(exc),
        )


def _resume_outbox_id(approval_id: str) -> str:
    return f"workflow-resume:{approval_id}"


def _resume_outbox_statement(
    *,
    approval_id: str,
    concept_id: str,
    thread_id: str,
    decision: str,
):
    outbox_id = _resume_outbox_id(approval_id)
    statement = pg_insert(workflow_resume_outbox).values(
        outbox_id=outbox_id,
        approval_id=approval_id,
        concept_id=concept_id,
        thread_id=thread_id,
        decision=decision,
        status="pending",
        attempt_count=0,
        last_error=None,
    )
    return statement.on_conflict_do_update(
        index_elements=[workflow_resume_outbox.c.outbox_id],
        set_={
            "thread_id": thread_id,
            "decision": decision,
            "status": "pending",
            "last_error": None,
            "completed_at": None,
            "updated_at": datetime.now(timezone.utc),
        },
    )


async def _update_resume_outbox(
    db_session: Any | None,
    outbox_id: str,
    **values: Any,
) -> None:
    if db_session is None:
        return
    try:
        await db_session.execute(
            workflow_resume_outbox.update()
            .where(workflow_resume_outbox.c.outbox_id == outbox_id)
            .values(**values, updated_at=datetime.now(timezone.utc))
        )
        await db_session.commit()
    except Exception as exc:
        await _rollback_if_possible(db_session)
        log.warning(
            "approval.resume_outbox.update_failed",
            outbox_id=outbox_id,
            error=str(exc),
        )


async def _mark_resume_outbox_in_progress(
    db_session: Any | None, outbox_id: str
) -> None:
    if db_session is None:
        return
    try:
        await db_session.execute(
            workflow_resume_outbox.update()
            .where(workflow_resume_outbox.c.outbox_id == outbox_id)
            .values(
                status="in_progress",
                attempt_count=workflow_resume_outbox.c.attempt_count + 1,
                updated_at=datetime.now(timezone.utc),
            )
        )
        await db_session.commit()
    except Exception as exc:
        await _rollback_if_possible(db_session)
        log.warning(
            "approval.resume_outbox.update_failed",
            outbox_id=outbox_id,
            error=str(exc),
        )


async def _mark_resume_outbox_succeeded(db_session: Any | None, outbox_id: str) -> None:
    await _update_resume_outbox(
        db_session,
        outbox_id,
        status="succeeded",
        last_error=None,
        completed_at=datetime.now(timezone.utc),
    )


async def _mark_resume_outbox_failed(
    db_session: Any | None, outbox_id: str, error: str
) -> None:
    await _update_resume_outbox(
        db_session,
        outbox_id,
        status="failed",
        last_error=error[:1000],
    )


async def _record_snooze(
    *,
    concept_id: str,
    snoozed_by: str,
    reason: str,
    snooze_until: str | None,
    db_session: Any,
) -> None:
    listing_row = (
        (
            await db_session.execute(
                select(listings).where(listings.c.concept_id == concept_id)
            )
        )
        .mappings()
        .first()
    )
    if listing_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="listing not found"
        )
    listing = dict(listing_row)
    if listing.get("state") not in ("approval_requested", "needs_edits", "snoozed"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="listing is not in a snoozable state",
        )
    metadata = dict(_metadata_from_listing(listing))
    metadata["snoozed"] = {
        "snoozed_by": snoozed_by,
        "snoozed_at": datetime.now(timezone.utc).isoformat(),
        "reason": reason,
        "snooze_until": snooze_until,
    }
    result = await db_session.execute(
        listings.update()
        .where(listings.c.concept_id == concept_id)
        .where(listings.c.listing_id == listing["listing_id"])
        .values(state="snoozed", metadata=metadata)
    )
    if getattr(result, "rowcount", None) == 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="listing state changed concurrently",
        )
    await db_session.commit()


async def _record_approval_decision(
    *,
    concept_id: str,
    decision: str,
    decided_by: str,
    settings: Settings,
    db_session: Any | None,
    reason: str | None = None,
    snooze_until: str | None = None,
) -> str:
    current_state = _state_for_decision(decision)
    if decision == "queue":
        return current_state
    if db_session is None:
        return current_state
    if decision == "snooze":
        await _record_snooze(
            concept_id=concept_id,
            snoozed_by=decided_by,
            reason=reason or "",
            snooze_until=snooze_until,
            db_session=db_session,
        )
        return current_state
    if decision == "needs_edits":
        try:
            approval_context = await _get_approval_context_for_concept(
                concept_id, db_session
            )
            if not approval_context:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="pending approval not found",
                )
            if approval_context.get("decision"):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="approval already decided",
                )
            listing_id = approval_context.get("listing_id")
            if not listing_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="listing context unavailable",
                )
            listing = await _listing_for_approval_context(
                concept_id, listing_id, db_session
            )
            if not listing:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="listing not found",
                )
            if listing.get("state") != "approval_requested":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="approval is not awaiting edits",
                )
            requested_at = datetime.now(timezone.utc).isoformat()
            metadata = dict(_metadata_from_listing(listing))
            metadata["needs_edits"] = {
                "requested_by": decided_by,
                "requested_at": requested_at,
                "source": "approval_callback",
            }
            update = (
                listings.update()
                .where(listings.c.concept_id == concept_id)
                .where(listings.c.listing_id == listing["listing_id"])
                .where(listings.c.state == "approval_requested")
                .values(state="needs_edits", metadata=metadata)
            )
            result = await db_session.execute(update)
            if getattr(result, "rowcount", None) == 0:
                await _rollback_if_possible(db_session)
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="approval is not awaiting edits",
                )
            await db_session.commit()
            return current_state
        except HTTPException:
            raise
        except Exception as exc:
            await _rollback_if_possible(db_session)
            log.exception(
                "approval.needs_edits.persist_failed",
                concept_id=concept_id,
                error_type=type(exc).__name__,
            )
            raise

    try:
        approval_context = await _get_approval_context_for_concept(
            concept_id, db_session
        )
        thread_id = approval_context.get("thread_id") or ""
        approval_id = approval_context.get("approval_id") or _approval_id(concept_id)
        listing_id = approval_context.get("listing_id")
        existing_decision = approval_context.get("decision")
        if existing_decision:
            if existing_decision == decision:
                await _resume_workflow_after_decision(
                    settings,
                    _resume_outbox_id(approval_id),
                    thread_id,
                    decision,
                    db_session,
                    concept_id=concept_id,
                    listing_id=listing_id,
                )
                return current_state
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="approval already decided",
            )
        if decision == "approve" and approval_context.get("approval_id"):
            if not listing_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="listing context unavailable",
                )
            listing = await _listing_for_approval_context(
                concept_id, listing_id, db_session
            )
            if not listing:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="listing context unavailable",
                )
            if listing.get("state") == "needs_edits":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="approval packet needs edits",
                )

        result = await db_session.execute(
            approvals.update()
            .where(approvals.c.approval_id == _approval_id(concept_id))
            .where(approvals.c.decision.is_(None))
            .values(
                decision=decision,
                decided_by=decided_by,
                decided_at=datetime.now(timezone.utc),
            )
        )
        if getattr(result, "rowcount", None) == 0:
            await _rollback_if_possible(db_session)
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="pending approval not found",
            )
        if thread_id:
            await db_session.execute(
                _resume_outbox_statement(
                    approval_id=approval_id,
                    concept_id=concept_id,
                    thread_id=thread_id,
                    decision=decision,
                )
            )
        if reason and listing_id:
            try:
                listing = await _listing_for_approval_context(
                    concept_id, listing_id, db_session
                )
                if listing:
                    metadata = dict(_metadata_from_listing(listing))
                    metadata["decision_reason"] = {
                        "decision": decision,
                        "reason": reason,
                        "decided_by": decided_by,
                        "decided_at": datetime.now(timezone.utc).isoformat(),
                    }
                    await db_session.execute(
                        listings.update()
                        .where(listings.c.listing_id == listing_id)
                        .values(metadata=metadata)
                    )
            except Exception:
                pass  # reason capture is best-effort, don't fail the decision
        await db_session.commit()
    except HTTPException:
        raise
    except Exception as exc:
        await _rollback_if_possible(db_session)
        log.exception(
            "approval.decision.persist_failed",
            concept_id=concept_id,
            decision=decision,
            error_type=type(exc).__name__,
        )
        raise

    await _resume_workflow_after_decision(
        settings,
        _resume_outbox_id(approval_id),
        thread_id,
        decision,
        db_session,
        concept_id=concept_id,
        listing_id=listing_id,
    )
    return current_state


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
async def ready(settings: Settings = Depends(get_settings)) -> JSONResponse:
    status_code, payload = readiness(
        {
            "database": await check_database(settings.database_url),
            "telegram_bot_token": required_check(settings.telegram_bot_token),
            "internal_api_token": internal_token_check(settings.internal_api_token),
        }
    )
    return JSONResponse(payload, status_code=status_code)


@app.post("/approvals/send", dependencies=[Depends(_require_internal_token)])
async def send_approval(
    request: ApprovalSendRequest,
    settings: Settings = Depends(get_settings),
    telegram: TelegramClient = Depends(get_telegram_client),
    db_session: Any | None = Depends(get_db_session),
) -> dict:
    approval_id = _approval_id(request.concept_id)
    if db_session is not None:
        try:
            await db_session.execute(
                _approval_request_statement(
                    approval_id=approval_id,
                    concept_id=request.concept_id,
                    design_version_id=request.design_version_id or request.concept_id,
                    thread_id=request.thread_id,
                    listing_id=request.listing_id,
                )
            )
            await db_session.commit()
        except Exception as exc:
            await _rollback_if_possible(db_session)
            log.exception(
                "approval.request.persist_failed",
                concept_id=request.concept_id,
                error_type=type(exc).__name__,
            )
            raise

    listing = await _listing_for_concept(request.concept_id, db_session)
    fallback_listing = {
        "listing_id": request.listing_id or request.concept_id,
        "concept_id": request.concept_id,
        "state": "approval_requested",
        "metadata": {
            "rendered_asset_url": request.design_preview_url,
        },
    }
    approval_context = {
        "approval_id": approval_id,
        "concept_id": request.concept_id,
        "design_version_id": request.design_version_id or request.concept_id,
        "thread_id": request.thread_id,
        "listing_id": request.listing_id,
        "decision": None,
    }
    packet_listing = listing or fallback_listing
    if listing is not None:
        packet_listing = dict(listing)
        metadata = dict(_metadata_from_listing(packet_listing))
        if not metadata.get("rendered_asset_url"):
            metadata["rendered_asset_url"] = request.design_preview_url
        if not isinstance(metadata.get("approval_publish_context"), dict):
            seo_data = (
                metadata.get("seo_data")
                if isinstance(metadata.get("seo_data"), dict)
                else {}
            )
            metadata["approval_publish_context"] = (
                _approval_publish_context_from_settings(settings, seo_data)
            )
        packet_listing["metadata"] = metadata
    else:
        fallback_listing["metadata"]["approval_publish_context"] = (
            _approval_publish_context_from_settings(settings)
        )
    review_packet = _review_packet(approval_context, packet_listing)

    result = await telegram.send_approval_prompt(
        chat_id=request.chat_id,
        concept_id=request.concept_id,
        design_preview_url=request.design_preview_url,
        review_packet=review_packet,
    )

    message_id = result.get("result", {}).get("message_id")
    return {
        "approval_id": approval_id,
        "concept_id": request.concept_id,
        "status": "approval_requested",
        "telegram_message_id": message_id,
        "review_packet": review_packet,
    }


@app.post("/approvals/callback", dependencies=[Depends(_require_internal_token)])
async def handle_callback(
    request: ApprovalCallbackRequest,
    settings: Settings = Depends(get_settings),
    db_session: Any | None = Depends(get_db_session),
) -> dict[str, str]:
    try:
        decision, concept_id = request.data.split(":", 1)
        _state_for_decision(decision)
    except (ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "callback data must be one of "
                "approve|reject|block|needs_edits|snooze|queue:<concept_id>"
            ),
        ) from exc

    current_state = await _record_approval_decision(
        concept_id=concept_id,
        decision=decision,
        decided_by=request.decided_by,
        settings=settings,
        db_session=db_session,
        reason=request.reason,
        snooze_until=request.snooze_until,
    )

    return {
        "approval_id": _approval_id(concept_id),
        "concept_id": concept_id,
        "decision": decision,
        "current_state": current_state,
        "decided_by": request.decided_by,
    }


# ---------------------------------------------------------------------------
# Operator read endpoints — used by the operator sidecar and approval dashboard
# ---------------------------------------------------------------------------


class OperatorDecideRequest(BaseModel):
    decision: str = Field(pattern="^(approve|reject|block)$")
    decided_by: str = Field(min_length=1)
    reason: str | None = None


class SnoozeRequest(BaseModel):
    snoozed_by: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    snooze_until: str | None = None


class OwnerEditDraftRequest(BaseModel):
    requested_by: str = Field(min_length=1)
    edit_intent: str = Field(min_length=1)
    manual_patch: dict[str, Any] = Field(default_factory=dict)
    agent_assist: bool = True


class OwnerEditSubmitRequest(BaseModel):
    submitted_by: str = Field(min_length=1)


@app.get("/operator/approvals", dependencies=[Depends(_require_internal_token)])
async def list_approvals(
    store_id: str = Query(...),
    limit: int = Query(default=20, ge=1, le=100),
    db_session: Any | None = Depends(get_db_session),
) -> dict:
    if db_session is None:
        return {"pending_approvals": [], "total": 0}

    result = await db_session.execute(
        select(
            *_labeled_columns(approvals, "approval_"),
            *_labeled_columns(listings, "listing_"),
        )
        .join(listings, listings.c.concept_id == approvals.c.concept_id)
        .where(approvals.c.decision.is_(None))
        .where(listings.c.store_id == store_id)
        .order_by(approvals.c.requested_at.asc())
        .limit(limit)
    )
    rows = result.mappings().all()

    items = []
    for row in rows:
        row_dict = dict(row)
        approval = _unprefix_row(row_dict, "approval_")
        listing = _unprefix_row(row_dict, "listing_")
        items.append({**approval, "review_packet": _review_packet(approval, listing)})
    return {"pending_approvals": items, "total": len(items), "store_id": store_id}


@app.get(
    "/operator/approvals/{concept_id}", dependencies=[Depends(_require_internal_token)]
)
async def get_approval(
    concept_id: str,
    db_session: Any | None = Depends(get_db_session),
) -> dict:
    if db_session is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="db unavailable"
        )

    approval, listing = await _approval_and_listing(concept_id, db_session)
    return {
        **approval,
        "listing": listing or None,
        "review_packet": _review_packet(approval, listing),
    }


@app.get("/operator/listings", dependencies=[Depends(_require_internal_token)])
async def list_listings(
    store_id: str = Query(...),
    state: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    db_session: Any | None = Depends(get_db_session),
) -> dict:
    if db_session is None:
        return {"listings": [], "total": 0}

    q = select(listings).where(listings.c.store_id == store_id)
    if state:
        q = q.where(listings.c.state == state)
    q = q.order_by(listings.c.created_at.desc()).limit(limit)

    rows = (await db_session.execute(q)).mappings().all()
    items = [dict(r) for r in rows]
    return {
        "listings": items,
        "total": len(items),
        "store_id": store_id,
        "state_filter": state,
    }


@app.post(
    "/operator/approvals/{concept_id}/edit-draft",
    dependencies=[Depends(_require_internal_token)],
)
async def create_owner_edit_draft(
    concept_id: str,
    request: OwnerEditDraftRequest,
    db_session: Any | None = Depends(get_db_session),
) -> dict:
    if db_session is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="db unavailable"
        )

    approval, listing = await _approval_and_listing(concept_id, db_session)
    if approval.get("decision") is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="approval already decided",
        )

    base_metadata = _metadata_from_listing(listing)
    agent_patch, agent = (
        await _agent_patch_for_owner_edit(
            concept_id=concept_id,
            edit_intent=request.edit_intent,
            manual_patch=request.manual_patch,
            base_metadata=base_metadata,
            store_id=listing["store_id"],
        )
        if request.agent_assist
        else ({}, {"status": "skipped"})
    )
    merged_metadata = _deep_merge(
        _deep_merge(base_metadata, agent_patch), request.manual_patch
    )
    diff = _metadata_diff(base_metadata, merged_metadata)
    draft_id = f"owner-edit:{concept_id}:{uuid.uuid4()}"
    await db_session.execute(
        owner_edit_drafts.insert().values(
            draft_id=draft_id,
            concept_id=concept_id,
            approval_id=approval["approval_id"],
            base_listing_id=listing["listing_id"],
            base_design_version_id=approval["design_version_id"],
            status="draft",
            requested_by=request.requested_by,
            edit_intent=request.edit_intent,
            manual_patch=request.manual_patch,
            agent_patch=agent_patch,
            merged_metadata=merged_metadata,
            diff=diff,
        )
    )
    await db_session.commit()

    review_listing = {**listing, "metadata": merged_metadata}
    return {
        "draft_id": draft_id,
        "concept_id": concept_id,
        "status": "draft",
        "agent": agent,
        "manual_patch": request.manual_patch,
        "agent_patch": agent_patch,
        "diff": diff,
        "review_packet": _review_packet(approval, review_listing),
    }


@app.post(
    "/operator/approvals/{concept_id}/edit-draft/{draft_id}/submit",
    dependencies=[Depends(_require_internal_token)],
)
async def submit_owner_edit_draft(
    concept_id: str,
    draft_id: str,
    request: OwnerEditSubmitRequest,
    db_session: Any | None = Depends(get_db_session),
) -> dict:
    if db_session is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="db unavailable"
        )

    approval, listing = await _approval_and_listing(concept_id, db_session)
    if approval.get("decision") is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="approval already decided",
        )

    draft_row = (
        (
            await db_session.execute(
                select(owner_edit_drafts)
                .where(owner_edit_drafts.c.concept_id == concept_id)
                .where(owner_edit_drafts.c.draft_id == draft_id)
            )
        )
        .mappings()
        .first()
    )
    if draft_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="edit draft not found"
        )
    draft = _row_dict(draft_row)
    if draft.get("status") != "draft":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="edit draft already submitted",
        )
    if (
        draft.get("approval_id") != approval["approval_id"]
        or draft.get("base_listing_id") != listing["listing_id"]
        or draft.get("base_design_version_id") != approval["design_version_id"]
    ):
        _raise_stale_edit_draft()

    metadata = dict(draft["merged_metadata"])
    metadata.pop("needs_edits", None)
    policy_decision, audit_result = _policy_and_audit_for_owner_edit(metadata)
    submitted_metadata = {
        **metadata,
        "policy_decision": policy_decision,
        "audit_result": audit_result,
        "owner_edit": {
            "draft_id": draft_id,
            "requested_by": draft["requested_by"],
            "submitted_by": request.submitted_by,
            "edit_intent": draft["edit_intent"],
            "diff": draft.get("diff") or {},
        },
    }
    await db_session.execute(
        listings.update()
        .where(listings.c.concept_id == concept_id)
        .where(listings.c.listing_id == listing["listing_id"])
        .values(state="approval_requested", metadata=submitted_metadata)
    )
    await db_session.execute(
        approvals.update()
        .where(approvals.c.approval_id == approval["approval_id"])
        .values(
            design_version_id=draft_id,
            decision=None,
            decided_by=None,
            decided_at=None,
        )
    )
    await db_session.execute(
        owner_edit_drafts.update()
        .where(owner_edit_drafts.c.draft_id == draft_id)
        .where(owner_edit_drafts.c.status == "draft")
        .values(status="submitted", submitted_at=datetime.now(timezone.utc))
    )
    await db_session.execute(
        owner_edit_drafts.update()
        .where(owner_edit_drafts.c.concept_id == concept_id)
        .where(owner_edit_drafts.c.draft_id != draft_id)
        .where(owner_edit_drafts.c.status == "draft")
        .values(status="superseded")
    )
    await db_session.commit()

    listing = {**listing, "state": "approval_requested", "metadata": submitted_metadata}
    approval = {**approval, "design_version_id": draft_id, "decision": None}
    return {
        "draft_id": draft_id,
        "concept_id": concept_id,
        "status": "submitted",
        "diff": draft.get("diff") or {},
        "review_packet": _review_packet(approval, listing),
    }


@app.post(
    "/operator/approvals/{concept_id}/decide",
    dependencies=[Depends(_require_internal_token)],
)
async def operator_decide(
    concept_id: str,
    request: OperatorDecideRequest,
    settings: Settings = Depends(get_settings),
    db_session: Any | None = Depends(get_db_session),
) -> dict:
    """Confirm-gated approval decision for the operator sidecar."""
    if db_session is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="db unavailable"
        )

    current_state = await _record_approval_decision(
        concept_id=concept_id,
        decision=request.decision,
        decided_by=request.decided_by,
        settings=settings,
        db_session=db_session,
        reason=request.reason,
    )
    log.info(
        "operator.decide",
        concept_id=concept_id,
        decision=request.decision,
        decided_by=request.decided_by,
    )
    return {
        "concept_id": concept_id,
        "decision": request.decision,
        "decided_by": request.decided_by,
        "current_state": current_state,
    }


@app.post(
    "/operator/approvals/{concept_id}/snooze",
    dependencies=[Depends(_require_internal_token)],
)
async def snooze_approval(
    concept_id: str,
    request: SnoozeRequest,
    db_session: Any | None = Depends(get_db_session),
) -> dict:
    """Snooze a pending approval — defer review with a reason and optional reminder."""
    if db_session is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="db unavailable"
        )
    await _record_snooze(
        concept_id=concept_id,
        snoozed_by=request.snoozed_by,
        reason=request.reason,
        snooze_until=request.snooze_until,
        db_session=db_session,
    )
    log.info("operator.snooze", concept_id=concept_id, snoozed_by=request.snoozed_by)
    return {
        "concept_id": concept_id,
        "current_state": "snoozed",
        "snoozed_by": request.snoozed_by,
        "reason": request.reason,
        "snooze_until": request.snooze_until,
    }


# Mount cockpit router (read-only operator views) with internal token guard.
from pod.operator.cockpit import router as _cockpit_router  # noqa: E402  # pyright: ignore[reportMissingImports]

app.include_router(_cockpit_router, dependencies=[Depends(_require_internal_token)])
