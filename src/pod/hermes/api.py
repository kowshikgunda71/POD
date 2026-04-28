from fastapi import Depends, FastAPI, Header, HTTPException, status

from pod.config import Settings
from pod.contracts.hermes import HermesInput, HermesOutput
from pod.hermes.invoke import invoke

app = FastAPI(title="POD Hermes API")


def get_settings() -> Settings:
    return Settings()


def _require_internal_token(
    x_token: str | None = Header(default=None, alias="X-Token"),
    settings: Settings = Depends(get_settings),
) -> None:
    if x_token != settings.internal_api_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid internal token",
        )


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/hermes/invoke", dependencies=[Depends(_require_internal_token)])
async def invoke_hermes(request: HermesInput) -> HermesOutput:
    return await invoke(request)
