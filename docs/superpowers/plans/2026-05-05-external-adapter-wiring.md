# External Adapter Wiring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wire `render_node` (Canva + R2) and `publish_node` (Etsy / Printify / Shopify) with credential-check mock fallback, and add Shopify as a first-class marketplace adapter.

**Architecture:** Each node checks credentials in `Settings` — if absent, generates mock data (placeholder URL or ULID listing ID) and continues. When credentials are present, real adapter calls happen. Same pattern already used by `approval_node`. `ShopifyClient` is a new adapter in `src/pod/adapters/shopify.py` using Shopify Admin API GraphQL.

**Tech Stack:** FastAPI, SQLAlchemy asyncpg, httpx, respx (tests), boto3 (R2 upload), ulid-py, Shopify Admin GraphQL API 2024-10

---

## File Map

| File | Action | Responsibility |
|------|--------|----------------|
| `src/pod/config.py` | Modify | Add `canva_access_token`, `shopify_store_domain`, `shopify_access_token`, `store_marketplace` |
| `src/pod/contracts/evidence.py` | Modify | Add `"shopify"` to `Literal["etsy", "printify"]` |
| `src/pod/evidence/bundler.py` | Modify | Add `"shopify"` to `Literal["etsy", "printify"]` |
| `src/pod/adapters/shopify.py` | Create | `ShopifyClient` — `create_product` + `publish_product` via Shopify Admin GraphQL |
| `src/pod/workflows/nodes.py` | Modify | Add `_render_asset`, `_upload_to_r2`, `_publish_to_marketplace` helpers; update `render_node` and `publish_node` |
| `tests/pod/adapters/test_shopify.py` | Create | ShopifyClient unit tests via respx |
| `tests/pod/workflows/test_graph.py` | Modify | Add render_node and publish_node mock/real dispatch tests |

---

## Task 1: Config + Literal expansion

**Files:**
- Modify: `src/pod/config.py`
- Modify: `src/pod/contracts/evidence.py`
- Modify: `src/pod/evidence/bundler.py`

- [ ] **Step 1: Add new Settings fields**

In `src/pod/config.py`, add after `canva_client_secret`:

```python
    canva_access_token: str = ""
```

Add after `printify_shop_id`:

```python
    shopify_store_domain: str = ""
    shopify_access_token: str = ""
    store_marketplace: Literal["etsy", "printify", "shopify"] = "etsy"
```

Add `from typing import Literal` at the top of `src/pod/config.py`.

Full updated `src/pod/config.py`:

```python
from typing import Literal
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str
    openai_api_key: str = ""
    database_url: str
    redis_url: str = "redis://localhost:6379/0"
    store_id: str

    etsy_client_id: str = ""
    etsy_client_secret: str = ""
    etsy_shop_id: str = ""

    printify_api_key: str = ""
    printify_shop_id: str = ""

    shopify_store_domain: str = ""
    shopify_access_token: str = ""
    store_marketplace: Literal["etsy", "printify", "shopify"] = "etsy"

    canva_client_id: str = ""
    canva_client_secret: str = ""
    canva_access_token: str = ""

    telegram_bot_token: str = ""
    telegram_chat_id: int = 0

    aws_region: str = "us-east-1"
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    sqs_queue_url: str = ""

    r2_bucket: str = "pod-assets"
    r2_endpoint_url: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""

    internal_api_token: str = "changeme"
    approval_api_url: str = "http://localhost:8000"
    workflow_runner_api_url: str = "http://localhost:8001"
    litellm_config_path: str = "config/litellm.yaml"
```

- [ ] **Step 2: Expand marketplace Literal in evidence contracts**

In `src/pod/contracts/evidence.py`, change line:
```python
    marketplace: Literal["etsy", "printify"]
```
to:
```python
    marketplace: Literal["etsy", "printify", "shopify"]
```

- [ ] **Step 3: Expand marketplace Literal in bundler**

In `src/pod/evidence/bundler.py`, change:
```python
    marketplace: Literal["etsy", "printify"],
```
to:
```python
    marketplace: Literal["etsy", "printify", "shopify"],
```

- [ ] **Step 4: Run tests + pyright to verify nothing broke**

```bash
cd /Users/kowshikgunda/POD && uv run pytest tests/ -q --tb=short && uv run pyright src/
```

Expected: `103 passed`, `0 errors`.

- [ ] **Step 5: Commit**

```bash
git add src/pod/config.py src/pod/contracts/evidence.py src/pod/evidence/bundler.py
git commit -m "feat: add shopify/canva config fields and expand marketplace Literal"
```

---

## Task 2: ShopifyClient adapter

**Files:**
- Create: `src/pod/adapters/shopify.py`
- Create: `tests/pod/adapters/test_shopify.py`

- [ ] **Step 1: Write failing tests**

Create `tests/pod/adapters/test_shopify.py`:

```python
import pytest
import respx
import httpx

from pod.adapters.shopify import ShopifyClient


@pytest.mark.asyncio
@respx.mock
async def test_create_product_sends_graphql_mutation():
    store_domain = "test-store.myshopify.com"
    route = respx.post(
        f"https://{store_domain}/admin/api/2024-10/graphql.json"
    ).mock(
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
    import json
    body = json.loads(request_body)
    assert "productCreate" in body["query"]


@pytest.mark.asyncio
@respx.mock
async def test_publish_product_sends_publishable_publish():
    store_domain = "test-store.myshopify.com"
    route = respx.post(
        f"https://{store_domain}/admin/api/2024-10/graphql.json"
    ).mock(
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
    await client.publish_product("gid://shopify/Product/123")

    assert route.called
    body = json.loads(route.calls[0].request.content)
    assert "publishablePublish" in body["query"]


@pytest.mark.asyncio
@respx.mock
async def test_create_product_raises_on_user_errors():
    store_domain = "test-store.myshopify.com"
    respx.post(
        f"https://{store_domain}/admin/api/2024-10/graphql.json"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "productCreate": {
                        "product": None,
                        "userErrors": [
                            {"field": "title", "message": "Title too long"}
                        ],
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
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/pod/adapters/test_shopify.py -v
```

Expected: `ERROR` — `ModuleNotFoundError: No module named 'pod.adapters.shopify'`

- [ ] **Step 3: Implement ShopifyClient**

Create `src/pod/adapters/shopify.py`:

```python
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

    async def publish_product(self, product_id: str) -> None:
        payload = {
            "query": _PUBLISH_PRODUCT_MUTATION,
            "variables": {
                "id": product_id,
                "input": {"publicationIds": []},
            },
        }
        r = await self._http.post(_GRAPHQL_PATH, content=_json.dumps(payload))
        r.raise_for_status()
        data = r.json().get("data", {}).get("publishablePublish", {})
        errors = data.get("userErrors", [])
        if errors:
            raise RuntimeError(f"Shopify publishablePublish errors: {errors}")
        log.info("shopify.product.published", product_id=product_id)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/pod/adapters/test_shopify.py -v
```

Expected: `3 passed`

- [ ] **Step 5: Run full suite**

```bash
uv run pytest tests/ -q --tb=short
```

Expected: `106 passed`

- [ ] **Step 6: Commit**

```bash
git add src/pod/adapters/shopify.py tests/pod/adapters/test_shopify.py
git commit -m "feat: add ShopifyClient adapter with productCreate and publishablePublish"
```

---

## Task 3: Wire render_node

**Files:**
- Modify: `src/pod/workflows/nodes.py`
- Modify: `tests/pod/workflows/test_graph.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/pod/workflows/test_graph.py`:

```python
import contextlib
# (already imported at top)

from pod.workflows.nodes import render_node

# Add this import at top of file if not present:
# from pod.workflows.nodes import render_node


@contextlib.asynccontextmanager
async def _no_db():
    yield None


@pytest.mark.asyncio
async def test_render_node_sets_placeholder_url_when_canva_not_configured(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")

    # No canva_access_token → placeholder path
    class FakeSettings:
        canva_access_token = ""
        r2_access_key_id = ""
        r2_endpoint_url = ""

    mocker.patch(
        "pod.workflows.nodes.Settings",
        return_value=FakeSettings(),
    )

    result = await render_node(
        ListingState(concept_id="concept-1", store_id="store-1")
    )

    assert result["current_state"] == "design_rendered"
    assert result["rendered_asset_url"] == "https://placeholder.pod/assets/concept-1.png"


@pytest.mark.asyncio
async def test_render_node_calls_canva_when_configured(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")

    class FakeSettings:
        canva_access_token = "canva-token"
        r2_access_key_id = ""
        r2_endpoint_url = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    mock_canva = mocker.AsyncMock()
    mock_canva.export_design.return_value = {
        "urls": ["https://canva.com/exports/concept-1.png"]
    }
    mocker.patch(
        "pod.workflows.nodes.CanvaClient",
        return_value=mock_canva,
    )

    result = await render_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            design_spec={"template_id": "tmpl-abc"},
        )
    )

    assert result["current_state"] == "design_rendered"
    assert result["rendered_asset_url"] == "https://canva.com/exports/concept-1.png"
    mock_canva.export_design.assert_called_once_with(design_id="tmpl-abc")
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/pod/workflows/test_graph.py::test_render_node_sets_placeholder_url_when_canva_not_configured tests/pod/workflows/test_graph.py::test_render_node_calls_canva_when_configured -v
```

Expected: both `FAILED` — render_node doesn't call `_render_asset` yet, `rendered_asset_url` not in result.

- [ ] **Step 3: Implement render_node helpers in nodes.py**

Add these imports at the top of `src/pod/workflows/nodes.py` (after existing imports):

```python
import boto3
from ulid import ULID

from pod.adapters.canva import CanvaClient
```

Add these helpers after `_state_with_latest_listing_metadata` (around line 128):

```python
def _placeholder_asset_url(concept_id: str) -> str:
    return f"https://placeholder.pod/assets/{concept_id}.png"


async def _render_asset(state: ListingState, settings) -> str:
    if not settings.canva_access_token:
        log.info(
            "workflow.render.mock",
            concept_id=state.get("concept_id"),
            reason="canva_access_token not configured",
        )
        return _placeholder_asset_url(state["concept_id"])

    template_id = (state.get("design_spec") or {}).get("template_id", "")
    if not template_id:
        log.warning(
            "workflow.render.no_template_id",
            concept_id=state.get("concept_id"),
        )
        return _placeholder_asset_url(state["concept_id"])

    try:
        client = CanvaClient(access_token=settings.canva_access_token)
        job = await client.export_design(design_id=template_id)
        urls = job.get("urls", [])
        if not urls:
            return _placeholder_asset_url(state["concept_id"])
        log.info(
            "workflow.render.canva_ok",
            concept_id=state.get("concept_id"),
            url=urls[0],
        )
        return urls[0]
    except Exception as exc:
        log.warning(
            "workflow.render.canva_failed",
            error=str(exc),
            concept_id=state.get("concept_id"),
        )
        return _placeholder_asset_url(state["concept_id"])


async def _upload_to_r2(concept_id: str, asset_url: str, settings) -> str:
    if not settings.r2_access_key_id or not settings.r2_endpoint_url:
        log.info(
            "workflow.render.r2_skip",
            concept_id=concept_id,
            reason="r2 credentials not configured",
        )
        return asset_url

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(asset_url)
            r.raise_for_status()
            asset_bytes = r.content

        s3 = boto3.client(
            "s3",
            endpoint_url=settings.r2_endpoint_url,
            aws_access_key_id=settings.r2_access_key_id,
            aws_secret_access_key=settings.r2_secret_access_key,
            region_name="auto",
        )
        key = f"assets/{concept_id}.png"
        s3.put_object(
            Bucket=settings.r2_bucket,
            Key=key,
            Body=asset_bytes,
            ContentType="image/png",
        )
        r2_url = f"{settings.r2_endpoint_url}/{settings.r2_bucket}/{key}"
        log.info("workflow.render.r2_ok", concept_id=concept_id, r2_url=r2_url)
        return r2_url
    except Exception as exc:
        log.warning(
            "workflow.render.r2_failed",
            error=str(exc),
            concept_id=concept_id,
        )
        return asset_url
```

Replace the existing `render_node` function:

```python
async def render_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="render", concept_id=state.get("concept_id"))
    from pod.config import Settings

    settings = Settings()  # pyright: ignore[reportCallIssue]
    asset_url = await _render_asset(state, settings)
    final_url = await _upload_to_r2(state["concept_id"], asset_url, settings)
    new_state: ListingState = cast(
        ListingState,
        {**state, "rendered_asset_url": final_url, "current_state": "design_rendered"},
    )
    async with _node_db() as session:
        await _persist_listing(new_state, session)
    return new_state
```

- [ ] **Step 4: Run new tests to verify they pass**

```bash
uv run pytest tests/pod/workflows/test_graph.py::test_render_node_sets_placeholder_url_when_canva_not_configured tests/pod/workflows/test_graph.py::test_render_node_calls_canva_when_configured -v
```

Expected: `2 passed`

- [ ] **Step 5: Run full test suite**

```bash
uv run pytest tests/ -q --tb=short
```

Expected: `108 passed`

- [ ] **Step 6: Commit**

```bash
git add src/pod/workflows/nodes.py tests/pod/workflows/test_graph.py
git commit -m "feat: wire render_node with Canva export and R2 upload, mock fallback when unconfigured"
```

---

## Task 4: Wire publish_node with marketplace dispatch

**Files:**
- Modify: `src/pod/workflows/nodes.py`
- Modify: `tests/pod/workflows/test_graph.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/pod/workflows/test_graph.py`:

```python
from pod.workflows.nodes import publish_node


@pytest.mark.asyncio
async def test_publish_node_uses_mock_listing_id_when_etsy_not_configured(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mocker.patch(
        "pod.workflows.nodes.build_bundle",
        return_value=mocker.MagicMock(evidence_bundle_id="bundle-1", bundle_hash="abc"),
    )
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )

    class FakeSettings:
        store_marketplace = "etsy"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            policy_decision={"decision": "pass", "rationale": "ok", "checked_rules": []},
        )
    )

    assert result["current_state"] == "published"
    assert result["listing_id"].startswith("mock-etsy-")


@pytest.mark.asyncio
async def test_publish_node_uses_mock_listing_id_when_shopify_not_configured(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mocker.patch(
        "pod.workflows.nodes.build_bundle",
        return_value=mocker.MagicMock(evidence_bundle_id="bundle-1", bundle_hash="abc"),
    )
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )

    class FakeSettings:
        store_marketplace = "shopify"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            policy_decision={"decision": "pass", "rationale": "ok", "checked_rules": []},
        )
    )

    assert result["current_state"] == "published"
    assert result["listing_id"].startswith("mock-shopify-")


@pytest.mark.asyncio
async def test_publish_node_passes_store_marketplace_to_build_bundle(mocker):
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mock_build = mocker.patch(
        "pod.workflows.nodes.build_bundle",
        return_value=mocker.MagicMock(evidence_bundle_id="bundle-1", bundle_hash="abc"),
    )
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )

    class FakeSettings:
        store_marketplace = "shopify"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    await publish_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            policy_decision={"decision": "pass", "rationale": "ok", "checked_rules": []},
        )
    )

    call_kwargs = mock_build.call_args
    assert call_kwargs.kwargs["marketplace"] == "shopify"
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/pod/workflows/test_graph.py::test_publish_node_uses_mock_listing_id_when_etsy_not_configured tests/pod/workflows/test_graph.py::test_publish_node_uses_mock_listing_id_when_shopify_not_configured tests/pod/workflows/test_graph.py::test_publish_node_passes_store_marketplace_to_build_bundle -v
```

Expected: `3 FAILED` — `publish_node` doesn't call `_publish_to_marketplace` yet, `listing_id` is `"corr-1"` not `"mock-etsy-..."`.

- [ ] **Step 3: Add imports to nodes.py**

Add to the imports section of `src/pod/workflows/nodes.py`:

```python
from pod.adapters.etsy import EtsyClient
from pod.adapters.printify import PrintifyClient
from pod.adapters.shopify import ShopifyClient
```

Add `_publish_to_marketplace` helper after `_upload_to_r2`:

```python
async def _publish_to_marketplace(state: ListingState, settings) -> str:
    marketplace = settings.store_marketplace
    seo = state.get("seo_data") or {}
    title = seo.get("title") or state.get("concept_id", "untitled")
    description = seo.get("description") or ""
    price = float(seo.get("price", 19.99))
    tags = seo.get("tags") or []
    image_url = state.get("rendered_asset_url") or _placeholder_asset_url(state["concept_id"])

    if marketplace == "etsy":
        if not settings.etsy_client_id:
            mock_id = f"mock-etsy-{ULID()}"
            log.info("workflow.publish.mock", marketplace="etsy", listing_id=mock_id)
            return mock_id
        client = EtsyClient(
            client_id=settings.etsy_client_id,
            access_token=settings.etsy_client_secret,
            shop_id=settings.etsy_shop_id,
        )
        result = await client.create_listing(
            title=title,
            description=description,
            price=price,
            quantity=999,
            tags=tags[:13],
        )
        listing_id = str(result.get("listing_id", ULID()))
        log.info("workflow.publish.etsy_ok", listing_id=listing_id)
        return listing_id

    if marketplace == "printify":
        if not settings.printify_api_key:
            mock_id = f"mock-printify-{ULID()}"
            log.info("workflow.publish.mock", marketplace="printify", listing_id=mock_id)
            return mock_id
        client = PrintifyClient(
            api_key=settings.printify_api_key,
            shop_id=settings.printify_shop_id,
        )
        product = await client.create_product(
            title=title,
            blueprint_id=3,
            print_provider_id=1,
            variants=[],
            print_areas=[],
        )
        product_id = str(product.get("id", ULID()))
        await client.publish_product(product_id)
        log.info("workflow.publish.printify_ok", product_id=product_id)
        return product_id

    if marketplace == "shopify":
        if not settings.shopify_access_token:
            mock_id = f"mock-shopify-{ULID()}"
            log.info("workflow.publish.mock", marketplace="shopify", listing_id=mock_id)
            return mock_id
        client = ShopifyClient(
            store_domain=settings.shopify_store_domain,
            access_token=settings.shopify_access_token,
        )
        product_id = await client.create_product(
            title=title,
            description=description,
            price=price,
            tags=tags,
            image_url=image_url,
        )
        await client.publish_product(product_id)
        log.info("workflow.publish.shopify_ok", product_id=product_id)
        return product_id

    mock_id = f"mock-{marketplace}-{ULID()}"
    log.warning("workflow.publish.unknown_marketplace", marketplace=marketplace)
    return mock_id
```

- [ ] **Step 4: Update publish_node to use settings + marketplace dispatch**

Replace the existing `publish_node` in `src/pod/workflows/nodes.py`:

```python
async def publish_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="publish", concept_id=state.get("concept_id"))
    async with _node_db() as session:
        state = await _state_with_latest_listing_metadata(state, session)

    from pod.config import Settings

    settings = Settings()  # pyright: ignore[reportCallIssue]
    now = datetime.now(timezone.utc)
    listing_id = state.get("correlation_id") or state["concept_id"]

    policy_raw = state.get("policy_decision") or {}
    policy_decision = PolicyDecision(
        decision=policy_raw.get("decision", "pass"),
        rationale=policy_raw.get("rationale", "no policy check recorded"),
        checked_rules=policy_raw.get("checked_rules", []),
    )

    try:
        marketplace_listing_id = await _publish_to_marketplace(state, settings)
        bundle = await build_bundle(
            concept_id=state["concept_id"],
            store_id=state["store_id"],
            listing_id=marketplace_listing_id,
            marketplace=settings.store_marketplace,
            approval_chain=[],
            asset_urls=[u for u in [state.get("rendered_asset_url")] if u],
            policy_decision=policy_decision,
            hermes_audit_refs=[r.get("node", "") for r in state.get("hermes_runs", [])],
            timestamps=BundleTimestamps(
                concept_created=now,
                design_rendered=now,
                approved=now,
                published=now,
            ),
        )
        evidence_bundle_id = bundle.evidence_bundle_id
        log.info(
            "workflow.evidence.built",
            bundle_hash=bundle.bundle_hash,
            concept_id=state.get("concept_id"),
        )
    except Exception as exc:
        log.error(
            "workflow.publish.failed",
            error=str(exc),
            concept_id=state.get("concept_id"),
        )
        new_state: ListingState = {
            **state,
            "listing_id": listing_id,
            "current_state": "dead_letter",
            "error": f"publish failed: {exc}",
        }
        async with _node_db() as session:
            await _persist_listing(new_state, session)
        return new_state

    new_state: ListingState = {
        **state,
        "listing_id": marketplace_listing_id,
        "evidence_bundle_id": evidence_bundle_id,
        "current_state": "published",
    }
    async with _node_db() as session:
        await _persist_listing(new_state, session)
    return new_state
```

- [ ] **Step 5: Run new tests to verify they pass**

```bash
uv run pytest tests/pod/workflows/test_graph.py::test_publish_node_uses_mock_listing_id_when_etsy_not_configured tests/pod/workflows/test_graph.py::test_publish_node_uses_mock_listing_id_when_shopify_not_configured tests/pod/workflows/test_graph.py::test_publish_node_passes_store_marketplace_to_build_bundle -v
```

Expected: `3 passed`

- [ ] **Step 6: Update the existing publish_node dead-letter test**

`test_publish_node_dead_letters_when_evidence_bundle_fails` now needs a `Settings` mock since `publish_node` calls `Settings()`. Update it in `tests/pod/workflows/test_graph.py`:

```python
async def test_publish_node_dead_letters_when_evidence_bundle_fails(mocker):
    mocker.patch(
        "pod.workflows.nodes.build_bundle",
        side_effect=RuntimeError("bundle broken"),
    )
    mocker.patch("pod.workflows.nodes._node_db", _no_db)
    mocker.patch("pod.workflows.nodes._persist_listing")
    mocker.patch(
        "pod.workflows.nodes._state_with_latest_listing_metadata",
        side_effect=lambda s, _: s,
    )

    class FakeSettings:
        store_marketplace = "etsy"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    result = await publish_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            correlation_id="corr-1",
            policy_decision={"decision": "pass", "rationale": "ok"},
        )
    )

    assert result["current_state"] == "dead_letter"
    assert "publish failed" in result["error"]
```

Also update `test_publish_node_hydrates_latest_listing_metadata_before_bundle` — add `Settings` mock and `_publish_to_marketplace` stub:

```python
async def test_publish_node_hydrates_latest_listing_metadata_before_bundle(mocker):
    # ... keep all existing FakeMappings / FakeSession / fake_db setup unchanged ...

    class FakeSettings:
        store_marketplace = "etsy"
        etsy_client_id = ""
        printify_api_key = ""
        shopify_access_token = ""

    mocker.patch("pod.workflows.nodes.Settings", return_value=FakeSettings())

    # ... keep rest of test unchanged ...
```

- [ ] **Step 7: Run the full test suite**

```bash
uv run pytest tests/ -q --tb=short
```

Expected: `111 passed`

- [ ] **Step 8: Run ruff and pyright**

```bash
uv run ruff check src/ tests/ && uv run pyright src/
```

Expected: `All checks passed!` and `0 errors`

- [ ] **Step 9: Commit**

```bash
git add src/pod/workflows/nodes.py tests/pod/workflows/test_graph.py
git commit -m "feat: wire publish_node to Etsy/Printify/Shopify with mock fallback, marketplace from settings"
```

---

## Task 5: Full regression + pyright

- [ ] **Step 1: Run complete suite**

```bash
uv run pytest tests/ -v --tb=short
```

Expected: All tests pass. Fix any failures before proceeding.

- [ ] **Step 2: Pyright**

```bash
uv run pyright src/
```

Expected: `0 errors`. If new errors introduced by `boto3` or `ShopifyClient` imports, add `# pyright: ignore[...]` with a comment explaining the limitation.

- [ ] **Step 3: Ruff format check**

```bash
uv run ruff format --check src/ tests/
```

Expected: clean. If not: `uv run ruff format src/ tests/`

- [ ] **Step 4: Commit docs**

```bash
git add docs/superpowers/specs/2026-05-05-external-adapter-wiring-design.md docs/superpowers/plans/2026-05-05-external-adapter-wiring.md
git commit -m "docs: external adapter wiring spec and implementation plan"
```
