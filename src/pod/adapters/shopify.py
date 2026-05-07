import json as _json

import httpx
import structlog

log = structlog.get_logger()

_GRAPHQL_PATH = "/graphql.json"

_CREATE_PRODUCT_MUTATION = """
mutation productCreate($input: ProductInput!) {
  productCreate(input: $input) {
    product {
      id
    }
    userErrors {
      field
      message
    }
  }
}
"""

_PUBLISH_PRODUCT_MUTATION = """
mutation publishablePublish($id: ID!, $input: PublishablePublishInput!) {
  publishablePublish(id: $id, input: $input) {
    publishable {
      availablePublicationCount
    }
    userErrors {
      field
      message
    }
  }
}
"""


class ShopifyClient:
    def __init__(self, store_domain: str, access_token: str):
        self._http = httpx.AsyncClient(
            base_url=f"https://{store_domain}/admin/api/2024-10",
            headers={
                "X-Shopify-Access-Token": access_token,
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )

    async def create_product(
        self,
        title: str,
        description: str,
        price: float,
        tags: list[str],
        image_url: str,
    ) -> str:
        payload = {
            "query": _CREATE_PRODUCT_MUTATION,
            "variables": {
                "input": {
                    "title": title,
                    "descriptionHtml": description,
                    "tags": tags,
                    "variants": [{"price": str(price)}],
                    "images": [{"src": image_url}],
                }
            },
        }
        r = await self._http.post(_GRAPHQL_PATH, content=_json.dumps(payload))
        r.raise_for_status()
        data = r.json().get("data", {}).get("productCreate", {})
        errors = data.get("userErrors", [])
        if errors:
            raise RuntimeError(f"Shopify productCreate errors: {errors}")
        product_id: str = data["product"]["id"]
        log.info("shopify.product.created", product_id=product_id)
        return product_id

    async def publish_product(
        self, product_id: str, publication_ids: list[str]
    ) -> None:
        if not publication_ids:
            raise RuntimeError("Shopify publication IDs are required")
        payload = {
            "query": _PUBLISH_PRODUCT_MUTATION,
            "variables": {
                "id": product_id,
                "input": {"publicationIds": publication_ids},
            },
        }
        r = await self._http.post(_GRAPHQL_PATH, content=_json.dumps(payload))
        r.raise_for_status()
        data = r.json().get("data", {}).get("publishablePublish", {})
        errors = data.get("userErrors", [])
        if errors:
            raise RuntimeError(f"Shopify publishablePublish errors: {errors}")
        available_count = (data.get("publishable") or {}).get(
            "availablePublicationCount", 0
        )
        if available_count < 1:
            raise RuntimeError("Shopify product is not available on any publication")
        log.info("shopify.product.published", product_id=product_id)
