import uuid
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import JSONResponse
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from pydantic import BaseModel, Field

from pod.config import Settings
from pod.db import listings, make_engine, make_session_factory
from pod.observability.health import (
    check_database,
    internal_token_check,
    marketplace_config_check,
    readiness,
)
from pod.observability.logging import install_request_logging
from pod.workflows.graph import build_graph

app = FastAPI(title="POD Workflow Runner")
install_request_logging(app, service_name="workflow-runner")


class WorkflowStartRequest(BaseModel):
    concept_id: str = Field(min_length=1)
    store_id: str = Field(min_length=1)
    correlation_id: str | None = None
    idempotency_key: str | None = None
    concept_data: dict[str, Any] = {}


class WorkflowResumeRequest(BaseModel):
    thread_id: str = Field(min_length=1)
    decision: str = Field(pattern="^(approve|reject|block)$")
    concept_id: str | None = None
    listing_id: str | None = None


def get_settings() -> Settings:
    return Settings()  # pyright: ignore[reportCallIssue]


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


def _checkpoint_database_url(database_url: str) -> str:
    return database_url.replace("postgresql+asyncpg://", "postgresql://")


async def _persist_terminal_listing_state(
    settings: Settings,
    *,
    concept_id: str | None,
    listing_id: str | None,
    current_state: str,
) -> None:
    if not concept_id:
        return

    engine = make_engine(settings.database_url)
    factory = make_session_factory(engine)
    async with factory() as session:
        statement = listings.update().where(listings.c.concept_id == concept_id)
        if listing_id:
            statement = statement.where(listings.c.listing_id == listing_id)
        await session.execute(statement.values(state=current_state))
        await session.commit()
    await engine.dispose()


async def get_workflow_graph(settings: Settings = Depends(get_settings)):
    checkpoint_url = _checkpoint_database_url(settings.database_url)
    if (
        not hasattr(app.state, "workflow_graph")
        or app.state.workflow_database_url != checkpoint_url
    ):
        await close_workflow_resources()
        app.state.workflow_database_url = checkpoint_url
        app.state.workflow_checkpointer_cm = AsyncPostgresSaver.from_conn_string(
            checkpoint_url
        )
        app.state.workflow_checkpointer = (
            await app.state.workflow_checkpointer_cm.__aenter__()
        )
        await app.state.workflow_checkpointer.setup()
        app.state.workflow_graph = build_graph(
            checkpointer=app.state.workflow_checkpointer
        )
    yield app.state.workflow_graph


@app.on_event("shutdown")
async def close_workflow_resources() -> None:
    checkpointer_cm = getattr(app.state, "workflow_checkpointer_cm", None)
    if checkpointer_cm is not None:
        await checkpointer_cm.__aexit__(None, None, None)
    app.state.workflow_checkpointer_cm = None
    app.state.workflow_checkpointer = None
    app.state.workflow_graph = None
    app.state.workflow_database_url = None


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
async def ready(
    settings: Settings = Depends(get_settings),
    graph=Depends(get_workflow_graph),
) -> JSONResponse:
    status_code, payload = readiness(
        {
            "database": await check_database(settings.database_url),
            "internal_api_token": internal_token_check(settings.internal_api_token),
            "marketplace_config": marketplace_config_check(settings),
            "workflow_graph": {
                "status": "ok" if hasattr(graph, "ainvoke") else "error",
                "message": "graph compiled"
                if hasattr(graph, "ainvoke")
                else "graph missing ainvoke",
            },
        }
    )
    return JSONResponse(payload, status_code=status_code)


@app.post(
    "/workflows/{workflow_name}/start",
    dependencies=[Depends(_require_internal_token)],
)
async def start_workflow(
    workflow_name: str,
    request: WorkflowStartRequest,
    graph=Depends(get_workflow_graph),
) -> dict[str, Any]:
    if workflow_name != "listing":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="unknown workflow",
        )

    thread_id = (
        str(uuid.uuid5(uuid.NAMESPACE_URL, f"pod:listing:{request.idempotency_key}"))
        if request.idempotency_key
        else str(uuid.uuid4())
    )
    config = {"configurable": {"thread_id": thread_id}}
    initial_state = {
        "concept_id": request.concept_id,
        "store_id": request.store_id,
        "correlation_id": request.correlation_id or request.concept_id,
        "thread_id": thread_id,
        "current_state": "concept_ingested",
        "concept_data": request.concept_data,
    }
    result = await graph.ainvoke(initial_state, config=config)
    return {
        "workflow": workflow_name,
        "concept_id": result["concept_id"],
        "thread_id": thread_id,
        "current_state": result.get("current_state", "approval_requested"),
        "approval_id": result.get("approval_id"),
    }


@app.post(
    "/workflows/{workflow_name}/resume",
    dependencies=[Depends(_require_internal_token)],
)
async def resume_workflow(
    workflow_name: str,
    request: WorkflowResumeRequest,
    settings: Settings = Depends(get_settings),
    graph=Depends(get_workflow_graph),
) -> dict[str, Any]:
    if workflow_name != "listing":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="unknown workflow",
        )

    config = {"configurable": {"thread_id": request.thread_id}}
    if request.decision in {"reject", "block"}:
        current_state = "rejected" if request.decision == "reject" else "blocked"
        await graph.aupdate_state(
            config,
            {"current_state": current_state},
            as_node="approval",
        )
        await _persist_terminal_listing_state(
            settings,
            concept_id=request.concept_id,
            listing_id=request.listing_id,
            current_state=current_state,
        )
        return {
            "workflow": workflow_name,
            "thread_id": request.thread_id,
            "current_state": current_state,
        }

    result = await graph.ainvoke(Command(resume=request.decision), config=config)
    return {
        "workflow": workflow_name,
        "thread_id": request.thread_id,
        "current_state": result.get("current_state", "published"),
    }
