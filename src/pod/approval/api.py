from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
import structlog

from pod.adapters.telegram import TelegramClient
from pod.config import Settings
from pod.db import approvals, listings, make_engine, make_session_factory
from pod.observability.health import check_database, readiness, required_check
from pod.observability.logging import install_request_logging

app = FastAPI(title="POD Approval Surface")
install_request_logging(app, service_name="approval-api")
log = structlog.get_logger()


class ApprovalSendRequest(BaseModel):
    chat_id: int
    concept_id: str = Field(min_length=1)
    thread_id: str = ""
    design_preview_url: str = Field(min_length=1)
    design_version_id: str | None = None


class ApprovalCallbackRequest(BaseModel):
    callback_query_id: str = Field(min_length=1)
    data: str = Field(min_length=1)
    decided_by: str = Field(min_length=1)


def get_settings() -> Settings:
    return Settings()


def get_telegram_client(settings: Settings = Depends(get_settings)) -> TelegramClient:
    return TelegramClient(bot_token=settings.telegram_bot_token)


async def get_db_session(
    settings: Settings = Depends(get_settings),
) -> AsyncIterator[Any]:
    engine = make_engine(settings.database_url)
    session_factory = make_session_factory(engine)
    async with session_factory() as session:
        yield session
    await engine.dispose()


def _require_internal_token(
    x_token: str | None = Header(default=None, alias="X-Token"),
    settings: Settings = Depends(get_settings),
) -> None:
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
    }[decision]


TERMINAL_DECISIONS = {"approve", "reject", "block"}


def _approval_request_statement(
    approval_id: str,
    concept_id: str,
    design_version_id: str,
    thread_id: str = "",
):
    statement = pg_insert(approvals).values(
        approval_id=approval_id,
        concept_id=concept_id,
        design_version_id=design_version_id,
        thread_id=thread_id,
        decision=None,
        decided_by=None,
    )
    return statement.on_conflict_do_update(
        index_elements=[approvals.c.approval_id],
        set_={
            "concept_id": concept_id,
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
        select(approvals.c.thread_id, approvals.c.decision).where(
            approvals.c.concept_id == concept_id
        )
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
    thread_id: str,
    decision: str,
) -> None:
    if decision not in TERMINAL_DECISIONS or not thread_id:
        return

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{settings.workflow_runner_api_url}/workflows/listing/resume",
                json={"thread_id": thread_id, "decision": decision},
                headers={"X-Token": settings.internal_api_token},
            )
            response.raise_for_status()
    except Exception as exc:
        log.warning(
            "approval.callback.resume_failed",
            thread_id=thread_id,
            decision=decision,
            error=str(exc),
        )


async def _record_approval_decision(
    *,
    concept_id: str,
    decision: str,
    decided_by: str,
    settings: Settings,
    db_session: Any | None,
) -> str:
    current_state = _state_for_decision(decision)
    if decision == "queue" or db_session is None:
        return current_state

    try:
        approval_context = await _get_approval_context_for_concept(
            concept_id, db_session
        )
        thread_id = approval_context.get("thread_id") or ""
        existing_decision = approval_context.get("decision")
        if existing_decision:
            if existing_decision == decision:
                await _resume_workflow_after_decision(settings, thread_id, decision)
                return current_state
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="approval already decided",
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

    await _resume_workflow_after_decision(settings, thread_id, decision)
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
            "internal_api_token": required_check(settings.internal_api_token),
        }
    )
    return JSONResponse(payload, status_code=status_code)


@app.post("/approvals/send", dependencies=[Depends(_require_internal_token)])
async def send_approval(
    request: ApprovalSendRequest,
    telegram: TelegramClient = Depends(get_telegram_client),
    db_session: Any | None = Depends(get_db_session),
) -> dict:
    if db_session is not None:
        try:
            await db_session.execute(
                _approval_request_statement(
                    approval_id=_approval_id(request.concept_id),
                    concept_id=request.concept_id,
                    design_version_id=request.design_version_id or request.concept_id,
                    thread_id=request.thread_id,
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

    result = await telegram.send_approval_prompt(
        chat_id=request.chat_id,
        concept_id=request.concept_id,
        design_preview_url=request.design_preview_url,
    )

    message_id = result.get("result", {}).get("message_id")
    return {
        "approval_id": _approval_id(request.concept_id),
        "concept_id": request.concept_id,
        "status": "approval_requested",
        "telegram_message_id": message_id,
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
            detail="callback data must be one of approve|reject|block|queue:<concept_id>",
        ) from exc

    current_state = await _record_approval_decision(
        concept_id=concept_id,
        decision=decision,
        decided_by=request.decided_by,
        settings=settings,
        db_session=db_session,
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


@app.get("/operator/approvals", dependencies=[Depends(_require_internal_token)])
async def list_approvals(
    store_id: str = Query(...),
    limit: int = Query(default=20, ge=1, le=100),
    db_session: Any | None = Depends(get_db_session),
) -> dict:
    if db_session is None:
        return {"pending_approvals": [], "total": 0}

    rows = (
        (
            await db_session.execute(
                select(approvals)
                .where(approvals.c.decision.is_(None))
                .order_by(approvals.c.requested_at.asc())
                .limit(limit)
            )
        )
        .mappings()
        .all()
    )

    items = [dict(r) for r in rows]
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

    row = (
        (
            await db_session.execute(
                select(approvals).where(approvals.c.concept_id == concept_id)
            )
        )
        .mappings()
        .first()
    )

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="approval not found"
        )
    return dict(row)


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
