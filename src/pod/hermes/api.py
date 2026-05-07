from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import JSONResponse

from pod.config import Settings
from pod.contracts.hermes import HermesInput, HermesOutput
from pod.hermes.invoke import invoke
from pod.observability.health import (
    check_database,
    internal_token_check,
    readiness,
    required_check,
)
from pod.observability.logging import install_request_logging
from pod.sidecar.mcp_server import mcp_endpoint

app = FastAPI(title="POD Hermes API")
install_request_logging(app, service_name="hermes-api")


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


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
async def ready(settings: Settings = Depends(get_settings)) -> JSONResponse:
    status_code, payload = readiness(
        {
            "database": await check_database(settings.database_url),
            "openai_api_key": required_check(settings.openai_api_key),
            "anthropic_api_key": required_check(settings.anthropic_api_key),
            "internal_api_token": internal_token_check(settings.internal_api_token),
        }
    )
    return JSONResponse(payload, status_code=status_code)


@app.post("/hermes/invoke", dependencies=[Depends(_require_internal_token)])
async def invoke_hermes(request: HermesInput) -> HermesOutput:
    return await invoke(request)


# Hermes Agent connects to POD through this read-only MCP surface. Keeping it
# on the existing Hermes API port avoids a second local service and matches the
# documented `http://localhost:8002/mcp` sidecar config.
app.add_api_route(
    "/mcp",
    mcp_endpoint,
    methods=["POST"],
    dependencies=[Depends(_require_internal_token)],
    include_in_schema=False,
)
