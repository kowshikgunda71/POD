import httpx
import structlog
from ulid import ULID

log = structlog.get_logger()
_BASE = "https://openapi.etsy.com/v3"


class EtsyClient:
    def __init__(
        self, client_id: str, client_secret: str, access_token: str, shop_id: str
    ):
        self._shop_id = shop_id
        api_key = f"{client_id}:{client_secret}" if client_secret else client_id
        self._http = httpx.AsyncClient(
            base_url=_BASE,
            headers={
                "x-api-key": api_key,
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
        self,
        title: str,
        description: str,
        price: float,
        quantity: int,
        tags: list[str],
        taxonomy_id: int = 0,
        shipping_profile_id: int = 0,
        idempotency_key: str | None = None,
    ) -> dict:
        idempotency_key = idempotency_key or str(ULID())
        payload = {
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
        }
        if taxonomy_id:
            payload["taxonomy_id"] = taxonomy_id
        if shipping_profile_id:
            payload["shipping_profile_id"] = shipping_profile_id
        r = await self._http.post(
            f"/application/shops/{self._shop_id}/listings",
            json=payload,
        )
        r.raise_for_status()
        log.info(
            "etsy.listing.created",
            listing_id=r.json().get("listing_id"),
            idempotency_key=idempotency_key,
            state="draft",
        )
        return r.json()

    async def activate_listing(self, listing_id: str) -> dict:
        r = await self._http.patch(
            f"/application/shops/{self._shop_id}/listings/{listing_id}",
            json={"state": "active"},
        )
        r.raise_for_status()
        log.info("etsy.listing.activated", listing_id=listing_id)
        return r.json()

    async def verify_inventory(self, listing_id: int) -> dict:
        r = await self._http.get(f"/application/listings/{listing_id}/inventory")
        r.raise_for_status()
        return r.json()
