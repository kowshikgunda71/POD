import asyncio
import contextlib
import json
from datetime import datetime, timezone
from typing import AsyncGenerator, cast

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
from pod.contracts.evidence import BundleTimestamps, PolicyDecision
from pod.contracts.hermes import HermesInput, HermesOutput
from pod.db import listings, make_engine, make_session_factory
from pod.evidence.bundler import build_bundle
from pod.hermes.invoke import invoke
from pod.policy.engine import check_policy
from pod.workflows.state import ListingState

log = structlog.get_logger()

PERSISTED_METADATA_KEYS = [
    "concept_data",
    "design_spec",
    "rendered_asset_url",
    "seo_data",
    "policy_decision",
    "audit_result",
    "approval_id",
    "listing_id",
    "evidence_bundle_id",
    "error",
    "hermes_runs",
    "owner_edit",
]


@contextlib.asynccontextmanager
async def _node_db() -> AsyncGenerator:
    try:
        from pod.config import Settings

        settings = Settings()  # pyright: ignore[reportCallIssue]
    except Exception:
        yield None
        return
    engine = make_engine(settings.database_url)
    factory = make_session_factory(engine)
    async with factory() as session:
        yield session
    await engine.dispose()


async def _persist_listing(state: ListingState, session) -> None:
    if session is None:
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


def _listing_metadata(state: ListingState) -> dict:
    return {key: state[key] for key in PERSISTED_METADATA_KEYS if key in state}


async def _state_with_latest_listing_metadata(
    state: ListingState, session
) -> ListingState:
    concept_id = state.get("concept_id")
    if session is None or not concept_id:
        return state
    listing_id = (
        state.get("listing_id")
        or state.get("correlation_id")
        or state.get("concept_id")
    )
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
                ContentType="image/png",
            )
            # TODO: add r2_public_base_url to Settings; r2_endpoint_url is the API endpoint, not public CDN
            return f"{settings.r2_endpoint_url}/{settings.r2_bucket}/{key}"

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


async def _publish_to_marketplace(state: ListingState, settings) -> str:
    marketplace = settings.store_marketplace
    seo = state.get("seo_data") or {}
    title = seo.get("title") or state.get("concept_id", "untitled")
    description = seo.get("description") or ""
    price = float(seo.get("price", 19.99))
    tags = seo.get("tags") or []
    image_url = state.get("rendered_asset_url") or _placeholder_asset_url(
        state["concept_id"]
    )

    if marketplace == "etsy":
        if not settings.etsy_client_id:
            mock_id = f"mock-etsy-{ULID()}"
            log.info("workflow.publish.mock", marketplace="etsy", listing_id=mock_id)
            return mock_id
        # TODO: add etsy_access_token to Settings (per-shop OAuth2 bearer token, not client_secret)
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
            log.info(
                "workflow.publish.mock", marketplace="printify", listing_id=mock_id
            )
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
        if not settings.shopify_access_token or not settings.shopify_store_domain:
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

    new_state: ListingState = {
        **state,
        "policy_decision": {
            "decision": result.decision,
            "rationale": result.rationale,
            "checked_rules": result.checked_rules,
        },
        "current_state": "policy_checked",
    }
    async with _node_db() as session:
        await _persist_listing(new_state, session)
    return new_state


async def approval_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="approval", concept_id=state.get("concept_id"))
    approval_id = f"approval:{state['concept_id']}"

    try:
        from pod.config import Settings

        settings = Settings()  # pyright: ignore[reportCallIssue]
        if not settings.telegram_chat_id or not settings.approval_api_url:
            raise RuntimeError("approval delivery not configured")

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{settings.approval_api_url}/approvals/send",
                json={
                    "chat_id": settings.telegram_chat_id,
                    "concept_id": state["concept_id"],
                    "thread_id": state.get("thread_id", ""),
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
        new_state: ListingState = cast(
            ListingState,
            {
                **state,
                "listing_id": listing_id,
                "current_state": "dead_letter",
                "error": f"publish failed: {exc}",
            },
        )
        async with _node_db() as session:
            await _persist_listing(new_state, session)
        return new_state

    new_state: ListingState = cast(
        ListingState,
        {
            **state,
            "listing_id": marketplace_listing_id,
            "evidence_bundle_id": evidence_bundle_id,
            "current_state": "published",
        },
    )
    async with _node_db() as session:
        await _persist_listing(new_state, session)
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
        new_state: ListingState = {
            **state,
            "audit_result": audit_result,
            "hermes_runs": _append_hermes_run(state, "audit", output),
            "current_state": "audit_complete",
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
