# External Adapter Wiring — Render, R2, and Marketplace Publish

**Date**: 2026-05-05
**Status**: Approved
**Scope**: Wire render_node (Canva + R2) and publish_node (Etsy / Printify / Shopify) with graceful mock fallback when credentials are absent. Add Shopify as a first-class marketplace.

---

## 1. Goals

- `render_node` produces a real `rendered_asset_url` — via Canva export + R2 upload when configured, via deterministic placeholder URL when not
- `publish_node` calls the correct marketplace adapter (Etsy, Printify, or Shopify) and stores a real `listing_id` when credentials are present; generates a ULID mock ID when they are not
- Both nodes follow the established pattern from `approval_node`: check credentials → real call or graceful fallback
- Shopify Admin API (GraphQL) added as third marketplace — `ShopifyClient` adapter in `src/pod/adapters/shopify.py`
- All external calls are mockable without a live service; existing 103 tests continue to pass

---

## 2. Mock Fallback Pattern

Same pattern `approval_node` already uses:

```python
from pod.config import Settings
settings = Settings()  # pyright: ignore[reportCallIssue]
if not settings.canva_access_token:
    # use placeholder URL
else:
    # call CanvaClient
```

When credentials are empty strings (`.env` not populated), nodes generate deterministic placeholder data and log at `INFO` level. When credentials are present, real API calls happen. No feature flag, no separate class — just a credential check.

---

## 3. render_node

### 3a. Canva render

`render_node` calls `_render_asset(state, settings) -> str` which returns `rendered_asset_url`.

```
if settings.canva_access_token:
    template_id = (state.get("design_spec") or {}).get("template_id", "")
    if not template_id:
        return placeholder_url(state["concept_id"])
    client = CanvaClient(access_token=settings.canva_access_token)
    job = await client.export_design(design_id=template_id)
    urls = job.get("urls", [])
    return urls[0] if urls else placeholder_url(state["concept_id"])
else:
    return placeholder_url(state["concept_id"])
```

Placeholder URL format: `f"https://placeholder.pod/assets/{concept_id}.png"`

### 3b. R2 upload

After getting an asset URL, `render_node` calls `_upload_to_r2(concept_id, asset_url, settings) -> str`:

```
if settings.r2_access_key_id and settings.r2_endpoint_url:
    # fetch asset bytes via httpx
    # upload to R2 via boto3 S3-compatible client
    # return R2 URL: f"https://{r2_bucket}.{r2_account_id}.r2.cloudflarestorage.com/{key}"
else:
    return asset_url  # passthrough
```

R2 key format: `f"assets/{concept_id}.png"`

### 3c. New Settings field

```python
canva_access_token: str = ""
```

### 3d. Updated render_node

```python
async def render_node(state: ListingState) -> ListingState:
    from pod.config import Settings
    settings = Settings()  # pyright: ignore[reportCallIssue]
    asset_url = await _render_asset(state, settings)
    final_url = await _upload_to_r2(state["concept_id"], asset_url, settings)
    new_state: ListingState = cast(ListingState, {
        **state,
        "rendered_asset_url": final_url,
        "current_state": "design_rendered",
    })
    async with _node_db() as session:
        await _persist_listing(new_state, session)
    return new_state
```

---

## 4. publish_node

### 4a. Marketplace selection

`Settings` gains:

```python
store_marketplace: Literal["etsy", "printify", "shopify"] = "etsy"
```

`publish_node` reads `settings.store_marketplace` to pick adapter.

### 4b. `_publish_to_marketplace(state, settings) -> str`

Returns `listing_id` string.

| Marketplace | Credential check | Real call | Mock ID |
|-------------|-----------------|-----------|---------|
| `"etsy"` | `settings.etsy_client_id` | `EtsyClient.create_listing(...)` | `f"mock-etsy-{ULID()}"` |
| `"printify"` | `settings.printify_api_key` | `PrintifyClient.create_product(...)` + `publish_product(...)` | `f"mock-printify-{ULID()}"` |
| `"shopify"` | `settings.shopify_access_token` | `ShopifyClient.create_product(...)` + `publish_product(...)` | `f"mock-shopify-{ULID()}"` |

### 4c. `marketplace` in evidence bundle

`build_bundle(marketplace=settings.store_marketplace, ...)` — replaces the hardcoded `"etsy"` on line 400 of `nodes.py`.

---

## 5. ShopifyClient

New file `src/pod/adapters/shopify.py`. Uses Shopify Admin API (2024-10) GraphQL endpoint.

### Init

```python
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
```

### `create_product`

GraphQL mutation `productCreate`. Returns product GID string.

Inputs: `title: str, description: str, price: float, tags: list[str], image_url: str`

### `publish_product`

GraphQL mutation `publishablePublish`. Takes product GID from `create_product`. Publishes to online store channel.

---

## 6. New Settings fields summary

```python
canva_access_token: str = ""
shopify_store_domain: str = ""
shopify_access_token: str = ""
store_marketplace: Literal["etsy", "printify", "shopify"] = "etsy"
```

---

## 7. Files Changed

| File | Action |
|------|--------|
| `src/pod/config.py` | Add 4 new fields |
| `src/pod/contracts/evidence.py` | Add `"shopify"` to `Literal` |
| `src/pod/evidence/bundler.py` | Add `"shopify"` to `Literal` |
| `src/pod/adapters/shopify.py` | New — ShopifyClient |
| `src/pod/workflows/nodes.py` | `_render_asset`, `_upload_to_r2`, `_publish_to_marketplace` helpers; update `render_node`, `publish_node` |
| `tests/pod/adapters/test_shopify.py` | New — ShopifyClient tests |
| `tests/pod/workflows/test_graph.py` | Add render_node and publish_node tests |

---

## 8. Testing

- `ShopifyClient`: respx mock, verify correct GraphQL mutations sent
- `render_node`: mock `_render_asset` + `_upload_to_r2`, verify `rendered_asset_url` set, `current_state == "design_rendered"`
- `render_node` mock path: no credentials set → placeholder URL used
- `publish_node` mock path: no credentials set → mock listing_id matches pattern `f"mock-{marketplace}-..."`
- `publish_node`: verify `marketplace` passed to `build_bundle` comes from `settings.store_marketplace`
- All existing 103 tests continue to pass
