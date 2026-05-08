import asyncio
import contextlib
import functools
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Literal, cast
from urllib.parse import urljoin

import boto3
import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ulid import ULID

from pod.adapters.canva import CanvaClient
from pod.adapters.etsy import EtsyClient
from pod.adapters.printify import PrintifyClient
from pod.adapters.shopify import ShopifyClient
from pod.config import Settings
from pod.contracts.evidence import ApprovalRecord, BundleTimestamps, PolicyDecision
from pod.contracts.hermes import HermesInput, HermesOutput
from pod.db import (
    approvals,
    evidence_bundles,
    listings,
    make_engine,
    make_session_factory,
)
from pod.evidence.bundler import build_bundle, persist_bundle, upload_bundle_to_r2
from pod.evidence.fetch import safe_fetch_bytes
from pod.hermes.invoke import invoke
from pod.policy.engine import check_policy
from pod.workflows.state import ListingState

log = structlog.get_logger()

PERSISTED_METADATA_KEYS = [
    "concept_created_at",
    "concept_data",
    "design_spec",
    "design_rendered_at",
    "rendered_asset_url",
    "seo_data",
    "policy_decision",
    "audit_result",
    "approval_id",
    "listing_id",
    "evidence_bundle_id",
    "approved_at",
    "published_at",
    "publish_idempotency_key",
    "evidence_error",
    "recovery_required_at",
    "error",
    "hermes_runs",
    "owner_edit",
    "needs_edits",
    "approval_publish_context",
]

ApprovalDecision = Literal["approve", "reject", "block"]
APPROVAL_DECISIONS: set[str] = {"approve", "reject", "block"}


class PublishInvariantError(RuntimeError):
    pass


class PartialMarketplacePublishError(RuntimeError):
    def __init__(self, message: str, *, listing_id: str, idempotency_key: str):
        super().__init__(message)
        self.listing_id = listing_id
        self.idempotency_key = idempotency_key


@dataclass(frozen=True)
class MarketplacePublishResult:
    listing_id: str
    idempotency_key: str
    dry_run: bool = False


def _runtime_mode(settings) -> str:
    return getattr(settings, "runtime_mode", "local")


def _is_production(settings) -> bool:
    return _runtime_mode(settings) == "production"


def _mock_publish_state(settings) -> Literal["mock_published", "dry_run_published"]:
    return (
        "dry_run_published"
        if _runtime_mode(settings) == "dry_run"
        else "mock_published"
    )


def _csv_values(value: str | list[str] | tuple[str, ...] | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in value.split(",") if item.strip()]


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _metadata_timestamp(value: datetime) -> str:
    return _as_utc(value).isoformat()


def _parse_metadata_timestamp(value: Any, fallback: datetime) -> datetime:
    if isinstance(value, datetime):
        return _as_utc(value)
    if isinstance(value, str) and value:
        try:
            return _as_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
        except ValueError:
            log.warning("workflow.timestamp.parse_failed", value=value)
    return _as_utc(fallback)


def _state_with_timestamp(
    state: ListingState,
    key: Literal[
        "concept_created_at", "design_rendered_at", "approved_at", "published_at"
    ],
    value: datetime | None = None,
) -> ListingState:
    if state.get(key):
        return state
    return cast(
        ListingState,
        {**state, key: _metadata_timestamp(value or datetime.now(timezone.utc))},
    )


@functools.lru_cache(maxsize=1)
def _get_session_factory():
    settings = Settings()  # pyright: ignore[reportCallIssue]
    engine = make_engine(settings.database_url)
    return make_session_factory(engine)


@contextlib.asynccontextmanager
async def _node_db() -> AsyncGenerator[Any, None]:
    try:
        factory = _get_session_factory()
    except Exception:
        yield None
        return
    async with factory() as session:
        yield session


async def _persist_listing(
    state: ListingState, session, *, fail_loud: bool = False
) -> None:
    if session is None:
        if fail_loud:
            raise RuntimeError("listing persistence unavailable")
        return
    try:
        metadata = _listing_metadata(state)
        stmt = (
            pg_insert(listings)
            .values(
                listing_id=state.get("correlation_id") or state["concept_id"],
                concept_id=state["concept_id"],
                store_id=state["store_id"],
                state=state.get("current_state", "concept_ingested"),
                metadata=metadata,
            )
            .on_conflict_do_update(
                index_elements=["listing_id"],
                set_={
                    "state": state.get("current_state"),
                    "metadata": metadata,
                },
            )
        )
        await session.execute(stmt)
        await session.commit()
    except Exception as exc:
        log.warning("workflow.db.persist_failed", error=str(exc))
        if fail_loud:
            raise


async def _persist_evidence_bundle(bundle, session) -> None:
    if session is None:
        return
    payload = bundle.model_dump(mode="json")
    stmt = (
        pg_insert(evidence_bundles)
        .values(
            evidence_bundle_id=bundle.evidence_bundle_id,
            concept_id=bundle.concept_id,
            store_id=bundle.store_id,
            listing_id=bundle.listing_id,
            marketplace=bundle.marketplace,
            bundle_hash=bundle.bundle_hash,
            r2_key=bundle.r2_key,
            created_at=bundle.created_at,
            payload=payload,
        )
        .on_conflict_do_update(
            index_elements=["evidence_bundle_id"],
            set_={
                "bundle_hash": bundle.bundle_hash,
                "r2_key": bundle.r2_key,
                "payload": payload,
            },
        )
    )
    await session.execute(stmt)
    await session.commit()


def _listing_metadata(state: ListingState) -> dict:
    return {key: state[key] for key in PERSISTED_METADATA_KEYS if key in state}


def _approval_publish_context(state: ListingState, settings) -> dict[str, Any]:
    seo = state.get("seo_data") or {}
    marketplace = getattr(settings, "store_marketplace", "etsy")
    runtime_mode = _runtime_mode(settings)
    price = float(seo.get("price", 19.99))
    if runtime_mode == "production":
        if marketplace == "etsy":
            publish_effect = f"etsy_{getattr(settings, 'etsy_listing_state', 'draft')}"
        else:
            publish_effect = f"{marketplace}_live_publish"
    else:
        publish_effect = _mock_publish_state(settings)
    return {
        "runtime_mode": runtime_mode,
        "marketplace": marketplace,
        "price": price,
        "publish_effect": publish_effect,
        "external_mutation": runtime_mode == "production",
        "etsy_listing_state": getattr(settings, "etsy_listing_state", "draft")
        if marketplace == "etsy"
        else None,
    }


async def _state_with_latest_listing_metadata(
    state: ListingState, session
) -> ListingState:
    concept_id = state.get("concept_id")
    if session is None or not concept_id:
        return state
    listing_id = state.get("correlation_id") or state.get("concept_id")
    try:
        row = (
            (
                await session.execute(
                    select(listings.c.metadata)
                    .where(listings.c.concept_id == concept_id)
                    .where(listings.c.listing_id == listing_id)
                )
            )
            .mappings()
            .first()
        )
    except Exception as exc:
        log.warning(
            "workflow.publish.metadata_hydrate_failed",
            concept_id=state.get("concept_id"),
            error=str(exc),
        )
        return state

    metadata = (row or {}).get("metadata") or {}
    if not isinstance(metadata, dict):
        return state
    return cast(
        ListingState,
        {
            **state,
            **{
                key: metadata[key] for key in PERSISTED_METADATA_KEYS if key in metadata
            },
        },
    )


async def _approval_chain_for_concept(
    concept_id: str,
    session,
) -> list[ApprovalRecord]:
    if session is None:
        return []

    try:
        rows = (
            (
                await session.execute(
                    select(approvals)
                    .where(approvals.c.concept_id == concept_id)
                    .order_by(approvals.c.requested_at.asc())
                )
            )
            .mappings()
            .all()
        )
    except Exception as exc:
        log.warning(
            "workflow.publish.approval_chain_fetch_failed",
            concept_id=concept_id,
            error=str(exc),
        )
        return []

    approval_chain: list[ApprovalRecord] = []
    for row in rows:
        approval = dict(row)
        decision = approval.get("decision")
        decided_at = approval.get("decided_at")
        if decision not in APPROVAL_DECISIONS or decided_at is None:
            continue
        approval_chain.append(
            ApprovalRecord(
                approval_id=str(
                    approval.get("approval_id") or f"approval:{concept_id}"
                ),
                decided_by=str(approval.get("decided_by") or "unknown"),
                decision=cast(ApprovalDecision, decision),
                decided_at=_parse_metadata_timestamp(
                    decided_at, datetime.now(timezone.utc)
                ),
            )
        )
    return approval_chain


async def _approval_context_for_publish(state: ListingState, session) -> dict:
    if session is None:
        return {}
    try:
        row = (
            (
                await session.execute(
                    select(approvals)
                    .where(approvals.c.concept_id == state["concept_id"])
                    .order_by(approvals.c.decided_at.desc().nullslast())
                )
            )
            .mappings()
            .first()
        )
    except Exception as exc:
        log.warning(
            "workflow.publish.approval_context_fetch_failed",
            concept_id=state.get("concept_id"),
            error=str(exc),
        )
        return {}
    return dict(row or {})


def _current_design_version(state: ListingState) -> str:
    owner_edit = state.get("owner_edit") or {}
    if isinstance(owner_edit, dict) and owner_edit.get("draft_id"):
        return str(owner_edit["draft_id"])
    design_spec = state.get("design_spec") or {}
    return str(design_spec.get("template_id") or state["concept_id"])


def _current_listing_id(state: ListingState) -> str:
    return state.get("correlation_id") or state["concept_id"]


def _assert_publish_invariants(
    state: ListingState,
    approval_context: dict,
    approval_chain: list[ApprovalRecord],
    settings,
) -> None:
    approval_id = approval_context.get("approval_id")
    if approval_context.get("decision") != "approve":
        raise PublishInvariantError("missing current approved approval")
    if not any(
        approval.approval_id == approval_id and approval.decision == "approve"
        for approval in approval_chain
    ):
        raise PublishInvariantError("approval chain does not include current approval")

    thread_id = state.get("thread_id")
    approved_thread_id = approval_context.get("thread_id")
    if not thread_id or not approved_thread_id or thread_id != approved_thread_id:
        raise PublishInvariantError("approval thread does not match workflow thread")

    approved_listing_id = approval_context.get("listing_id")
    if approved_listing_id and approved_listing_id != _current_listing_id(state):
        raise PublishInvariantError("approval listing does not match workflow listing")

    if approval_context.get("design_version_id") != _current_design_version(state):
        raise PublishInvariantError("approval design version is stale")

    if state.get("current_state") == "needs_edits" or state.get("needs_edits"):
        raise PublishInvariantError("approval packet needs edits")

    approved_publish_context = state.get("approval_publish_context")
    if not isinstance(approved_publish_context, dict):
        raise PublishInvariantError("approval publish context is missing")
    current_publish_context = _approval_publish_context(state, settings)
    for key in ("runtime_mode", "marketplace", "publish_effect", "external_mutation"):
        if approved_publish_context.get(key) != current_publish_context.get(key):
            raise PublishInvariantError("approval publish context changed")
    approved_price_raw = approved_publish_context.get("price")
    current_price_raw = current_publish_context.get("price")
    if approved_price_raw is None or current_price_raw is None:
        raise PublishInvariantError("approval publish context price is invalid")
    try:
        approved_price = float(approved_price_raw)
        current_price = float(current_price_raw)
    except (TypeError, ValueError) as exc:
        raise PublishInvariantError(
            "approval publish context price is invalid"
        ) from exc
    if approved_price != current_price:
        raise PublishInvariantError("approval publish context changed")

    if (state.get("policy_decision") or {}).get("decision") != "pass":
        raise PublishInvariantError("policy gate is not pass")

    if (state.get("audit_result") or {}).get("readiness") != "approve_ready":
        raise PublishInvariantError("audit gate is not approve_ready")

    preview_url = state.get("rendered_asset_url")
    if not preview_url or preview_url == "pending":
        raise PublishInvariantError("rendered asset is missing")


def _approved_at_for_bundle(
    state: ListingState,
    approval_chain: list[ApprovalRecord],
    fallback: datetime,
) -> datetime:
    for approval in reversed(approval_chain):
        if approval.decision == "approve":
            return _as_utc(approval.decided_at)
    return _parse_metadata_timestamp(state.get("approved_at"), fallback)


def _bundle_timestamps(
    state: ListingState,
    approval_chain: list[ApprovalRecord],
    published_at: datetime,
) -> BundleTimestamps:
    approved_at = _approved_at_for_bundle(state, approval_chain, published_at)
    return BundleTimestamps(
        concept_created=_parse_metadata_timestamp(
            state.get("concept_created_at"), published_at
        ),
        design_rendered=_parse_metadata_timestamp(
            state.get("design_rendered_at"), published_at
        ),
        approved=approved_at,
        published=_as_utc(published_at),
    )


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
    if not getattr(settings, "r2_access_key_id", "") or not getattr(
        settings, "r2_endpoint_url", ""
    ):
        log.info(
            "workflow.render.r2_skip",
            concept_id=concept_id,
            reason="r2 credentials not configured",
        )
        return asset_url

    try:
        asset_bytes, content_type = await safe_fetch_bytes(
            asset_url,
            max_bytes=25_000_000,
            allowed_content_types=("image/png", "image/jpeg", "image/webp"),
        )

        def _do_r2_upload() -> str:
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
                ContentType=content_type or "image/png",
            )
            public_base_url = getattr(settings, "r2_public_base_url", "")
            if not public_base_url:
                if _is_production(settings):
                    raise RuntimeError("r2_public_base_url is required in production")
                return f"cf-r2://{settings.r2_bucket}/{key}"
            return urljoin(f"{public_base_url.rstrip('/')}/", key)

        r2_url = await asyncio.to_thread(_do_r2_upload)
        log.info("workflow.render.r2_ok", concept_id=concept_id, r2_url=r2_url)
        return r2_url
    except Exception as exc:
        log.warning(
            "workflow.render.r2_failed",
            error=str(exc),
            concept_id=concept_id,
        )
        return asset_url


def _require_live_asset(state: ListingState, settings) -> None:
    if _is_production(settings) and not state.get("rendered_asset_url"):
        raise RuntimeError("rendered asset URL is required for production publish")


async def _publish_to_marketplace(
    state: ListingState, settings
) -> MarketplacePublishResult:
    marketplace = settings.store_marketplace
    seo = state.get("seo_data") or {}
    title = seo.get("title") or state.get("concept_id", "untitled")
    description = seo.get("description") or ""
    price = float(seo.get("price", 19.99))
    tags = seo.get("tags") or []
    image_url = state.get("rendered_asset_url") or _placeholder_asset_url(
        state["concept_id"]
    )
    idempotency_key = state.get("publish_idempotency_key") or str(ULID())
    _require_live_asset(state, settings)

    if marketplace == "etsy":
        if (
            not getattr(settings, "etsy_client_id", "")
            or not getattr(settings, "etsy_client_secret", "")
            or not getattr(settings, "etsy_access_token", "")
            or not getattr(settings, "etsy_shop_id", "")
        ):
            if _is_production(settings):
                raise RuntimeError("Etsy credentials are required in production")
            mock_id = f"mock-etsy-{ULID()}"
            log.info("workflow.publish.mock", marketplace="etsy", listing_id=mock_id)
            return MarketplacePublishResult(mock_id, idempotency_key, dry_run=True)
        if (
            _is_production(settings)
            and getattr(settings, "etsy_listing_state", "") == "active"
        ):
            if not getattr(settings, "etsy_taxonomy_id", 0):
                raise RuntimeError("Etsy taxonomy ID is required before activation")
            if not getattr(settings, "etsy_shipping_profile_id", 0):
                raise RuntimeError(
                    "Etsy shipping profile ID is required before activation"
                )
        client = EtsyClient(
            client_id=settings.etsy_client_id,
            client_secret=settings.etsy_client_secret,
            access_token=settings.etsy_access_token,
            shop_id=settings.etsy_shop_id,
        )
        result = await client.create_listing(
            title=title,
            description=description,
            price=price,
            quantity=999,
            tags=tags[:13],
            taxonomy_id=getattr(settings, "etsy_taxonomy_id", 0),
            shipping_profile_id=getattr(settings, "etsy_shipping_profile_id", 0),
            idempotency_key=idempotency_key,
        )
        listing_id = result.get("listing_id")
        if not listing_id:
            raise RuntimeError("Etsy create_listing response missing listing_id")
        listing_id = str(listing_id)
        if getattr(settings, "etsy_listing_state", "draft") == "active":
            try:
                await client.activate_listing(listing_id)
            except Exception as exc:
                raise PartialMarketplacePublishError(
                    f"Etsy listing created but activation failed: {exc}",
                    listing_id=listing_id,
                    idempotency_key=idempotency_key,
                ) from exc
        log.info(
            "workflow.publish.etsy_ok",
            listing_id=listing_id,
            state=getattr(settings, "etsy_listing_state", "draft"),
        )
        return MarketplacePublishResult(listing_id, idempotency_key)

    if marketplace == "printify":
        if not getattr(settings, "printify_api_key", ""):
            if _is_production(settings):
                raise RuntimeError("Printify credentials are required in production")
            mock_id = f"mock-printify-{ULID()}"
            log.info(
                "workflow.publish.mock", marketplace="printify", listing_id=mock_id
            )
            return MarketplacePublishResult(mock_id, idempotency_key, dry_run=True)
        variant_ids = _csv_values(getattr(settings, "printify_variant_ids", ""))
        placeholder = getattr(settings, "printify_print_area_placeholder", "")
        if _is_production(settings) and (not variant_ids or not placeholder):
            raise RuntimeError(
                "Printify variants and print area placeholder are required in production"
            )
        client = PrintifyClient(
            api_key=settings.printify_api_key,
            shop_id=settings.printify_shop_id,
        )
        if state.get("rendered_asset_url"):
            image_contents, _content_type = await safe_fetch_bytes(
                image_url,
                max_bytes=25_000_000,
                allowed_content_types=("image/png", "image/jpeg", "image/webp"),
            )
        else:
            image_contents = image_url.encode()
        uploaded = await client.upload_image(
            file_name=f"{state['concept_id']}.png",
            contents=image_contents,
        )
        image_id = uploaded.get("id")
        variants = [
            {"id": int(variant_id), "price": int(price * 100), "is_enabled": True}
            for variant_id in variant_ids
        ]
        print_areas = (
            [
                {
                    "variant_ids": [int(variant_id) for variant_id in variant_ids],
                    "placeholders": [
                        {
                            "position": placeholder,
                            "images": [
                                {"id": image_id, "x": 0.5, "y": 0.5, "scale": 1}
                            ],
                        }
                    ],
                }
            ]
            if image_id and variant_ids and placeholder
            else []
        )
        product = await client.create_product(
            title=title,
            blueprint_id=settings.printify_blueprint_id,
            print_provider_id=settings.printify_print_provider_id,
            variants=variants,
            print_areas=print_areas,
            idempotency_key=idempotency_key,
        )
        product_id = product.get("id")
        if not product_id:
            raise RuntimeError("Printify create_product response missing id")
        product_id = str(product_id)
        try:
            await client.publish_product(product_id)
        except Exception as exc:
            raise PartialMarketplacePublishError(
                f"Printify product created but publish failed: {exc}",
                listing_id=product_id,
                idempotency_key=idempotency_key,
            ) from exc
        log.info("workflow.publish.printify_ok", product_id=product_id)
        return MarketplacePublishResult(product_id, idempotency_key)

    if marketplace == "shopify":
        if not getattr(settings, "shopify_access_token", "") or not getattr(
            settings, "shopify_store_domain", ""
        ):
            if _is_production(settings):
                raise RuntimeError("Shopify credentials are required in production")
            mock_id = f"mock-shopify-{ULID()}"
            log.info("workflow.publish.mock", marketplace="shopify", listing_id=mock_id)
            return MarketplacePublishResult(mock_id, idempotency_key, dry_run=True)
        publication_ids = _csv_values(getattr(settings, "shopify_publication_ids", ""))
        if _is_production(settings) and not publication_ids:
            raise RuntimeError("Shopify publication IDs are required in production")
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
        try:
            await client.publish_product(product_id, publication_ids)
        except Exception as exc:
            raise PartialMarketplacePublishError(
                f"Shopify product created but publish failed: {exc}",
                listing_id=product_id,
                idempotency_key=idempotency_key,
            ) from exc
        log.info("workflow.publish.shopify_ok", product_id=product_id)
        return MarketplacePublishResult(product_id, idempotency_key)

    if _is_production(settings):
        raise RuntimeError(f"unsupported marketplace in production: {marketplace}")
    mock_id = f"mock-{marketplace}-{ULID()}"
    log.warning("workflow.publish.unknown_marketplace", marketplace=marketplace)
    return MarketplacePublishResult(mock_id, idempotency_key, dry_run=True)


def _correlation_id(state: ListingState) -> str:
    return state.get("correlation_id") or state["concept_id"]


def _append_hermes_run(
    state: ListingState, node: str, output: HermesOutput
) -> list[dict]:
    return [
        *state.get("hermes_runs", []),
        {
            "node": node,
            "role": _NODE_ROLES[node],
            "confidence_score": output.confidence_score,
            "escalation_recommended": output.escalation_recommended,
            "model_used": output.model_used,
            "tool_calls_succeeded": output.tool_calls_succeeded,
            "tool_calls_failed": output.tool_calls_failed,
            "cost_usd": output.cost_usd,
            "latency_ms": output.latency_ms,
            "turns_used": output.turns_used,
        },
    ]


def _next_state_after_hermes(
    state: ListingState,
    node: str,
    output: HermesOutput,
    payload_key: str,
    success_state: str,
) -> ListingState:
    role = _NODE_ROLES[node]
    if output.escalation_recommended:
        message = output.result.get("message") or output.reasoning_summary
        return cast(
            ListingState,
            {
                **state,
                payload_key: output.result,
                "hermes_runs": _append_hermes_run(state, node, output),
                "current_state": "dead_letter",
                "error": f"Hermes {role} escalated: {message}",
            },
        )

    return cast(
        ListingState,
        {
            **state,
            payload_key: output.result,
            "hermes_runs": _append_hermes_run(state, node, output),
            "current_state": success_state,
            "error": None,
        },
    )


_NODE_ROLES = {
    "research": "research_coordinator",
    "design_brief": "design_brief_normalizer",
    "seo": "seo_pre_processor",
    "audit": "listing_quality_auditor",
}


async def research_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="research", concept_id=state.get("concept_id"))
    state = _state_with_timestamp(state, "concept_created_at")
    async with _node_db() as session:
        output = await invoke(
            HermesInput(
                role="research_coordinator",
                task_prompt=json.dumps(
                    {
                        "concept_id": state.get("concept_id"),
                        "concept_data": state.get("concept_data", {}),
                    }
                ),
                store_id=state["store_id"],
                correlation_id=_correlation_id(state),
                skill_refs=[
                    "concept_researcher",
                    "llm_wiki_researcher",
                    "web_researcher",
                    "structured_output_enforcer",
                ],
            ),
            audit_conn=session,
        )
        new_state = _next_state_after_hermes(
            state, "research", output, "concept_data", "research_complete"
        )
        await _persist_listing(new_state, session)
    return new_state


async def design_brief_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="design_brief", concept_id=state.get("concept_id"))
    async with _node_db() as session:
        output = await invoke(
            HermesInput(
                role="design_brief_normalizer",
                task_prompt=json.dumps(
                    {
                        "concept_id": state.get("concept_id"),
                        "concept_data": state.get("concept_data", {}),
                    }
                ),
                store_id=state["store_id"],
                correlation_id=_correlation_id(state),
                skill_refs=["meme_concept_ideator", "structured_output_enforcer"],
            ),
            audit_conn=session,
        )
        new_state = _next_state_after_hermes(
            state, "design_brief", output, "design_spec", "design_spec_ready"
        )
        await _persist_listing(new_state, session)
    return new_state


async def render_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="render", concept_id=state.get("concept_id"))
    state = _state_with_timestamp(state, "concept_created_at")
    started_state = cast(ListingState, {**state, "current_state": "render_started"})
    async with _node_db() as session:
        await _persist_listing(started_state, session)
    settings = Settings()  # pyright: ignore[reportCallIssue]
    asset_url = await _render_asset(state, settings)
    final_url = await _upload_to_r2(state["concept_id"], asset_url, settings)
    new_state = _state_with_timestamp(
        cast(
            ListingState,
            {
                **state,
                "rendered_asset_url": final_url,
                "current_state": "design_rendered",
            },
        ),
        "design_rendered_at",
    )
    async with _node_db() as session:
        await _persist_listing(new_state, session)
    return new_state


async def seo_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="seo", concept_id=state.get("concept_id"))
    async with _node_db() as session:
        output = await invoke(
            HermesInput(
                role="seo_pre_processor",
                task_prompt=json.dumps(
                    {
                        "concept_id": state.get("concept_id"),
                        "design_spec": state.get("design_spec", {}),
                        "rendered_asset_url": state.get("rendered_asset_url"),
                    }
                ),
                store_id=state["store_id"],
                correlation_id=_correlation_id(state),
                skill_refs=["structured_output_enforcer"],
            ),
            audit_conn=session,
        )
        new_state = _next_state_after_hermes(
            state, "seo", output, "seo_data", "seo_complete"
        )
        await _persist_listing(new_state, session)
    return new_state


def route_after_hermes_node(state: ListingState) -> str:
    if state.get("current_state") == "dead_letter":
        return "halt"
    return "continue"


async def policy_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="policy", concept_id=state.get("concept_id"))
    concept_data = state.get("concept_data") or {}
    design_spec = state.get("design_spec") or {}

    content = " ".join(
        filter(
            None,
            [
                str(concept_data.get("title", "")),
                str(concept_data.get("description", "")),
                str(design_spec.get("product_type", "")),
            ],
        )
    )
    tags = concept_data.get("tags", []) + design_spec.get("tags", [])

    result = check_policy(content, tags)
    log.info(
        "workflow.policy", decision=result.decision, concept_id=state.get("concept_id")
    )

    current_state = "blocked" if result.decision == "fail" else "policy_checked"
    new_state: ListingState = {
        **state,
        "policy_decision": {
            "decision": result.decision,
            "rationale": result.rationale,
            "checked_rules": result.checked_rules,
        },
        "current_state": current_state,
    }
    async with _node_db() as session:
        await _persist_listing(new_state, session)
    return new_state


async def approval_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="approval", concept_id=state.get("concept_id"))
    approval_id = f"approval:{state['concept_id']}"

    try:
        settings = Settings()  # pyright: ignore[reportCallIssue]
        state = cast(
            ListingState,
            {
                **state,
                "approval_publish_context": _approval_publish_context(state, settings),
            },
        )
        if not settings.telegram_chat_id or not settings.approval_api_url:
            raise RuntimeError("approval delivery not configured")

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{settings.approval_api_url}/approvals/send",
                json={
                    "chat_id": settings.telegram_chat_id,
                    "concept_id": state["concept_id"],
                    "thread_id": state.get("thread_id", ""),
                    "listing_id": _current_listing_id(state),
                    "design_preview_url": state.get("rendered_asset_url") or "pending",
                    "design_version_id": (state.get("design_spec") or {}).get(
                        "template_id"
                    ),
                },
                headers={"X-Token": settings.internal_api_token},
                timeout=10.0,
            )
            resp.raise_for_status()
            approval_id = resp.json().get("approval_id", approval_id)
    except Exception as exc:
        log.warning(
            "workflow.approval.send_failed",
            error=str(exc),
            concept_id=state.get("concept_id"),
        )
        new_state: ListingState = {
            **state,
            "approval_id": approval_id,
            "current_state": "dead_letter",
            "error": f"approval delivery failed: {exc}",
        }
        async with _node_db() as session:
            await _persist_listing(new_state, session)
        return new_state

    new_state: ListingState = {
        **state,
        "approval_id": approval_id,
        "current_state": "approval_requested",
    }
    async with _node_db() as session:
        await _persist_listing(new_state, session)
    return new_state


async def publish_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="publish", concept_id=state.get("concept_id"))
    async with _node_db() as session:
        state = await _state_with_latest_listing_metadata(state, session)
        approval_chain = await _approval_chain_for_concept(state["concept_id"], session)
        approval_context = await _approval_context_for_publish(state, session)

    settings = Settings()  # pyright: ignore[reportCallIssue]
    fallback_approved_at = datetime.now(timezone.utc)
    approved_at = _approved_at_for_bundle(state, approval_chain, fallback_approved_at)
    state = _state_with_timestamp(state, "approved_at", approved_at)
    listing_id = state.get("correlation_id") or state["concept_id"]
    idempotency_key = state.get("publish_idempotency_key") or str(ULID())
    marketplace_listing_id = listing_id
    publish_idempotency_key = idempotency_key
    state = cast(ListingState, {**state, "publish_idempotency_key": idempotency_key})

    policy_raw = state.get("policy_decision") or {}
    policy_decision = PolicyDecision(
        decision=policy_raw.get("decision", "pass"),
        rationale=policy_raw.get("rationale", "no policy check recorded"),
        checked_rules=policy_raw.get("checked_rules", []),
    )

    try:
        _assert_publish_invariants(state, approval_context, approval_chain, settings)
        publish_result = await _publish_to_marketplace(state, settings)
        marketplace_listing_id = publish_result.listing_id
        publish_idempotency_key = publish_result.idempotency_key
        mutation_state = cast(
            ListingState,
            {
                **state,
                "listing_id": marketplace_listing_id,
                "publish_idempotency_key": publish_result.idempotency_key,
            },
        )
        async with _node_db() as session:
            await _persist_listing(
                mutation_state, session, fail_loud=not publish_result.dry_run
            )
        state = mutation_state
    except Exception as exc:
        if isinstance(exc, PartialMarketplacePublishError):
            marketplace_listing_id = exc.listing_id
            publish_idempotency_key = exc.idempotency_key
        log.error(
            "workflow.publish.failed",
            error=str(exc),
            concept_id=state.get("concept_id"),
        )
        new_state: ListingState = cast(
            ListingState,
            {
                **state,
                "listing_id": marketplace_listing_id,
                "publish_idempotency_key": publish_idempotency_key,
                "current_state": "dead_letter",
                "error": f"publish failed: {exc}",
            },
        )
        async with _node_db() as session:
            await _persist_listing(
                new_state,
                session,
                fail_loud=isinstance(exc, PartialMarketplacePublishError),
            )
        return new_state

    try:
        published_at = datetime.now(timezone.utc)
        state = _state_with_timestamp(state, "published_at", published_at)
        bundle = await build_bundle(
            concept_id=state["concept_id"],
            store_id=state["store_id"],
            listing_id=marketplace_listing_id,
            marketplace=settings.store_marketplace,
            approval_chain=approval_chain,
            asset_urls=[u for u in [state.get("rendered_asset_url")] if u],
            policy_decision=policy_decision,
            hermes_audit_refs=[r.get("node", "") for r in state.get("hermes_runs", [])],
            timestamps=_bundle_timestamps(state, approval_chain, published_at),
        )
        evidence_bundle_id = bundle.evidence_bundle_id
        log.info(
            "workflow.evidence.built",
            bundle_hash=bundle.bundle_hash,
            concept_id=state.get("concept_id"),
        )
        if not publish_result.dry_run:
            async with _node_db() as session:
                await persist_bundle(bundle, session)
            await upload_bundle_to_r2(bundle, settings)
    except Exception as exc:
        log.error(
            "workflow.evidence.finalize_failed",
            error=str(exc),
            concept_id=state.get("concept_id"),
            marketplace_listing_id=marketplace_listing_id,
        )
        recovery_state = (
            "publish_recovery_required" if not publish_result.dry_run else "dead_letter"
        )
        new_state: ListingState = cast(
            ListingState,
            {
                **state,
                "listing_id": marketplace_listing_id,
                "current_state": recovery_state,
                "evidence_error": str(exc),
                "recovery_required_at": _metadata_timestamp(datetime.now(timezone.utc)),
                "error": f"evidence finalization failed: {exc}",
            },
        )
        async with _node_db() as session:
            await _persist_listing(
                new_state, session, fail_loud=not publish_result.dry_run
            )
        return new_state

    new_state: ListingState = cast(
        ListingState,
        {
            **state,
            "listing_id": marketplace_listing_id,
            "evidence_bundle_id": evidence_bundle_id,
            "current_state": _mock_publish_state(settings)
            if publish_result.dry_run
            else "published",
        },
    )
    async with _node_db() as session:
        await _persist_listing(new_state, session, fail_loud=not publish_result.dry_run)
    return new_state


async def audit_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="audit", concept_id=state.get("concept_id"))
    async with _node_db() as session:
        output = await invoke(
            HermesInput(
                role="listing_quality_auditor",
                task_prompt=json.dumps(
                    {
                        "concept_id": state.get("concept_id"),
                        "concept_data": state.get("concept_data", {}),
                        "design_spec": state.get("design_spec", {}),
                        "seo_data": state.get("seo_data", {}),
                        "policy_decision": state.get("policy_decision", {}),
                        "rendered_asset_url": state.get("rendered_asset_url"),
                        "hermes_runs": state.get("hermes_runs", []),
                    }
                ),
                store_id=state["store_id"],
                correlation_id=_correlation_id(state),
                skill_refs=[
                    "listing_quality_auditor",
                    "structured_output_enforcer",
                    "trademark_screener",
                ],
            ),
            audit_conn=session,
        )
        audit_result = output.result
        current_state = (
            "blocked"
            if audit_result.get("readiness") == "block_recommended"
            else "audit_complete"
        )
        new_state: ListingState = {
            **state,
            "audit_result": audit_result,
            "hermes_runs": _append_hermes_run(state, "audit", output),
            "current_state": current_state,
            "error": None,
        }
        if output.escalation_recommended:
            new_state["current_state"] = "dead_letter"
            new_state["error"] = f"Listing audit escalated: {output.reasoning_summary}"
        await _persist_listing(new_state, session)
    return new_state


def route_after_audit(state: ListingState) -> str:
    if state.get("current_state") == "dead_letter":
        return "halt"
    readiness = (state.get("audit_result") or {}).get("readiness", "approve_ready")
    if readiness == "block_recommended":
        return "blocked"
    return "approval"


def route_after_policy(state: ListingState) -> str:
    decision = state.get("policy_decision", {}).get("decision", "pass")
    if decision == "fail":
        return "blocked"
    return "audit"


def route_after_approval(state: ListingState) -> str:
    current = state.get("current_state")
    if current == "rejected":
        return "rejected"
    if current == "blocked":
        return "blocked"
    return "publish"
