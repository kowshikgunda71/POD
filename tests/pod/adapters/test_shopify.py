import json

import httpx
import pytest
import respx

from pod.adapters.shopify import ShopifyClient


@pytest.mark.asyncio
@respx.mock
async def test_create_product_sends_graphql_mutation():
    store_domain = "test-store.myshopify.com"
    route = respx.post(f"https://{store_domain}/admin/api/2024-10/graphql.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "productCreate": {
                        "product": {"id": "gid://shopify/Product/123"},
                        "userErrors": [],
                    }
                }
            },
        )
    )

    client = ShopifyClient(store_domain=store_domain, access_token="shpat_test")
    product_id = await client.create_product(
        title="Lawyer Mug",
        description="Billable hours joke",
        price=19.99,
        tags=["lawyer", "gift"],
        image_url="https://placeholder.pod/assets/concept-1.png",
    )

    assert route.called
    assert product_id == "gid://shopify/Product/123"
    request_body = route.calls[0].request.content
    body = json.loads(request_body)
    assert "productCreate" in body["query"]


@pytest.mark.asyncio
@respx.mock
async def test_publish_product_sends_publishable_publish():
    store_domain = "test-store.myshopify.com"
    route = respx.post(f"https://{store_domain}/admin/api/2024-10/graphql.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "publishablePublish": {
                        "publishable": {"availablePublicationCount": 1},
                        "userErrors": [],
                    }
                }
            },
        )
    )

    client = ShopifyClient(store_domain=store_domain, access_token="shpat_test")
    await client.publish_product(
        "gid://shopify/Product/123",
        ["gid://shopify/Publication/456"],
    )

    assert route.called
    body = json.loads(route.calls[0].request.content)
    assert "publishablePublish" in body["query"]
    assert body["variables"]["input"]["publicationIds"] == [
        "gid://shopify/Publication/456"
    ]


@pytest.mark.asyncio
async def test_publish_product_requires_publication_ids():
    client = ShopifyClient(
        store_domain="test-store.myshopify.com",
        access_token="shpat_test",
    )
    with pytest.raises(RuntimeError, match="publication IDs are required"):
        await client.publish_product("gid://shopify/Product/123", [])


@pytest.mark.asyncio
@respx.mock
async def test_publish_product_raises_when_zero_channels_available():
    store_domain = "test-store.myshopify.com"
    respx.post(f"https://{store_domain}/admin/api/2024-10/graphql.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "publishablePublish": {
                        "publishable": {"availablePublicationCount": 0},
                        "userErrors": [],
                    }
                }
            },
        )
    )

    client = ShopifyClient(store_domain=store_domain, access_token="shpat_test")
    with pytest.raises(RuntimeError, match="not available"):
        await client.publish_product(
            "gid://shopify/Product/123",
            ["gid://shopify/Publication/456"],
        )


@pytest.mark.asyncio
@respx.mock
async def test_create_product_raises_on_user_errors():
    store_domain = "test-store.myshopify.com"
    respx.post(f"https://{store_domain}/admin/api/2024-10/graphql.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "productCreate": {
                        "product": None,
                        "userErrors": [{"field": "title", "message": "Title too long"}],
                    }
                }
            },
        )
    )

    client = ShopifyClient(store_domain=store_domain, access_token="shpat_test")
    with pytest.raises(RuntimeError, match="Shopify productCreate errors"):
        await client.create_product(
            title="x" * 256,
            description="desc",
            price=10.0,
            tags=[],
            image_url="https://placeholder.pod/assets/concept-1.png",
        )
