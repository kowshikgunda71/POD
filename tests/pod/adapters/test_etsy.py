import json

import httpx
import pytest
import respx

from pod.adapters.etsy import EtsyClient


@pytest.mark.asyncio
@respx.mock
async def test_create_listing_sends_oauth_and_draft_payload():
    route = respx.post(
        "https://openapi.etsy.com/v3/application/shops/shop-1/listings"
    ).mock(return_value=httpx.Response(200, json={"listing_id": 123}))

    client = EtsyClient(
        client_id="etsy-client",
        client_secret="etsy-secret",
        access_token="etsy-token",
        shop_id="shop-1",
    )
    result = await client.create_listing(
        title="Lawyer Mug",
        description="Billable hours joke",
        price=19.99,
        quantity=999,
        tags=["lawyer", "gift"],
    )

    assert result == {"listing_id": 123}
    assert route.calls[0].request.headers["x-api-key"] == "etsy-client:etsy-secret"
    assert route.calls[0].request.headers["Authorization"] == "Bearer etsy-token"
    body = json.loads(route.calls[0].request.content)
    assert body["state"] == "draft"
    assert body["title"] == "Lawyer Mug"


@pytest.mark.asyncio
@respx.mock
async def test_activate_listing_sends_active_state_patch():
    route = respx.patch(
        "https://openapi.etsy.com/v3/application/shops/shop-1/listings/123"
    ).mock(
        return_value=httpx.Response(200, json={"listing_id": 123, "state": "active"})
    )

    client = EtsyClient(
        client_id="etsy-client",
        client_secret="etsy-secret",
        access_token="etsy-token",
        shop_id="shop-1",
    )
    result = await client.activate_listing("123")

    assert result == {"listing_id": 123, "state": "active"}
    assert json.loads(route.calls[0].request.content) == {"state": "active"}
