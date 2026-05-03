import asyncio
import httpx
import structlog

log = structlog.get_logger()
_BASE = "https://api.canva.com/rest/v1"


class CanvaClient:
    def __init__(self, access_token: str):
        self._http = httpx.AsyncClient(
            base_url=_BASE,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=60.0,
        )

    async def create_design(self, asset_id: str, title: str) -> dict:
        r = await self._http.post(
            "/designs", json={"asset_id": asset_id, "title": title}
        )
        r.raise_for_status()
        return r.json()

    async def export_design(
        self, design_id: str, format: str = "PNG", poll_timeout_s: int = 60
    ) -> dict:
        r = await self._http.post(
            f"/designs/{design_id}/exports", json={"format": format}
        )
        r.raise_for_status()
        export_id = r.json()["job"]["id"]

        deadline = asyncio.get_event_loop().time() + poll_timeout_s
        while asyncio.get_event_loop().time() < deadline:
            status_r = await self._http.get(f"/exports/{export_id}")
            status_r.raise_for_status()
            job = status_r.json().get("job", {})
            if job.get("status") == "success":
                log.info("canva.export.complete", export_id=export_id)
                return job
            await asyncio.sleep(2)

        raise TimeoutError(
            f"Canva export {export_id} timed out after {poll_timeout_s}s"
        )

    async def get_brand_templates(self) -> dict:
        r = await self._http.get("/brand-templates")
        r.raise_for_status()
        return r.json()
