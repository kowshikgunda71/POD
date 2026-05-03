import httpx
import structlog
from ulid import ULID

log = structlog.get_logger()
_BASE = "https://openapi.etsy.com/v3"


class EtsyClient:
    def __init__(self, client_id: str, access_token: str, shop_id: str):
        self._shop_id = shop_id
        self._http = httpx.AsyncClient(
            base_url=_BASE,
            headers={
                "x-api-key": client_id,
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )

    async def get_listings(self) -> dict:
        r = await self._http.get(f"/application/shops/{self._shop_id}/listings")
        r.raise_for_status()
        return r.json()

    async def create_listing(
        self, title: str, description: str, price: float, quantity: int, tags: list[str]
    ) -> dict:
        idempotency_key = str(ULID())
        r = await self._http.post(
            f"/application/shops/{self._shop_id}/listings",
            json={
                "title": title,
                "description": description,
                "price": price,
                "quantity": quantity,
                "tags": tags,
                "idempotency_key": idempotency_key,
                "state": "draft",
                "type": "physical",
                "who_made": "i_did",
                "when_made": "made_to_order",
            },
        )
        r.raise_for_status()
        log.info(
            "etsy.listing.created",
            listing_id=r.json().get("listing_id"),
            idempotency_key=idempotency_key,
        )
        return r.json()

    async def verify_inventory(self, listing_id: int) -> dict:
        r = await self._http.get(f"/application/listings/{listing_id}/inventory")
        r.raise_for_status()
        return r.json()
