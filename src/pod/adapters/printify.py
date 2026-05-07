import base64
import httpx
import structlog
from ulid import ULID

log = structlog.get_logger()
_BASE = "https://api.printify.com/v1"


class PrintifyClient:
    def __init__(self, api_key: str, shop_id: str):
        self._shop_id = shop_id
        self._http = httpx.AsyncClient(
            base_url=_BASE,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30.0,
        )

    async def create_product(
        self,
        title: str,
        blueprint_id: int,
        print_provider_id: int,
        variants: list[dict],
        print_areas: list[dict],
        idempotency_key: str | None = None,
    ) -> dict:
        idempotency_key = idempotency_key or str(ULID())
        r = await self._http.post(
            f"/shops/{self._shop_id}/products.json",
            json={
                "title": title,
                "blueprint_id": blueprint_id,
                "print_provider_id": print_provider_id,
                "variants": variants,
                "print_areas": print_areas,
                "idempotency_key": idempotency_key,
            },
        )
        r.raise_for_status()
        log.info("printify.product.created", product_id=r.json().get("id"))
        return r.json()

    async def upload_image(self, file_name: str, contents: bytes) -> dict:
        r = await self._http.post(
            "/uploads/images.json",
            json={
                "file_name": file_name,
                "contents": base64.b64encode(contents).decode(),
            },
        )
        r.raise_for_status()
        return r.json()

    async def publish_product(self, product_id: str) -> dict:
        r = await self._http.post(
            f"/shops/{self._shop_id}/products/{product_id}/publish.json",
            json={
                "title": True,
                "description": True,
                "images": True,
                "variants": True,
                "tags": True,
            },
        )
        r.raise_for_status()
        return r.json()
