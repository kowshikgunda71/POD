import uuid
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import JSONResponse
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from pydantic import BaseModel, Field

from pod.config import Settings
from pod.observability.health import check_database, readiness
from pod.observability.logging import install_request_logging
from pod.workflows.graph import build_graph

app = FastAPI(title="POD Workflow Runner")
install_request_logging(app, service_name="workflow-runner")


class WorkflowStartRequest(BaseModel):
    concept_id: str = Field(min_length=1)
    store_id: str = Field(min_length=1)
    correlation_id: str | None = None
    concept_data: dict[str, Any] = {}


class WorkflowResumeRequest(BaseModel):
    thread_id: str = Field(min_length=1)
    decision: str = Field(pattern="^(approve|reject|block)$")


def get_settings() -> Settings:
    return Settings()  # pyright: ignore[reportCallIssue]


def _require_internal_token(
    x_token: str | None = Header(default=None, alias="X-Token"),
    settings: Settings = Depends(get_settings),
) -> None:
    if x_token != settings.internal_api_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid internal token",
        )


def _checkpoint_database_url(database_url: str) -> str:
    return database_url.replace("postgresql+asyncpg://", "postgresql://")


async def get_workflow_graph(settings: Settings = Depends(get_settings)):
    async with AsyncPostgresSaver.from_conn_string(
        _checkpoint_database_url(settings.database_url)
    ) as checkpointer:
        await checkpointer.setup()
        yield build_graph(checkpointer=checkpointer)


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

    thread_id = str(uuid.uuid4())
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
