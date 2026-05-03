from typing import Any

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from pod.observability.health import readiness
from pod.observability.logging import install_request_logging
from pod.workflows.graph import build_graph

app = FastAPI(title="POD Workflow Runner")
install_request_logging(app, service_name="workflow-runner")


class WorkflowStartRequest(BaseModel):
    concept_id: str = Field(min_length=1)
    store_id: str = Field(min_length=1)
    correlation_id: str | None = None
    concept_data: dict[str, Any] = {}


def get_workflow_graph():
    return build_graph()


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
async def ready(graph=Depends(get_workflow_graph)) -> JSONResponse:
    status_code, payload = readiness(
        {
            "workflow_graph": {
                "status": "ok" if hasattr(graph, "ainvoke") else "error",
                "message": "graph compiled"
                if hasattr(graph, "ainvoke")
                else "graph missing ainvoke",
            }
        }
    )
    return JSONResponse(payload, status_code=status_code)


@app.post("/workflows/{workflow_name}/start")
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

    initial_state = {
        "concept_id": request.concept_id,
        "store_id": request.store_id,
        "correlation_id": request.correlation_id or request.concept_id,
        "current_state": "concept_ingested",
        "concept_data": request.concept_data,
    }
    result = await graph.ainvoke(initial_state)
    return {
        "workflow": workflow_name,
        "concept_id": result["concept_id"],
        "current_state": result["current_state"],
        "approval_id": result.get("approval_id"),
    }
