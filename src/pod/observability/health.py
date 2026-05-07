from typing import Any

from sqlalchemy import text

from pod.db import make_engine

DEFAULT_INTERNAL_API_TOKENS = frozenset(
    {
        "changeme",
        "change_me_in_production",
        "docker-local-token",
        "replace_with_generated_internal_token_32_chars_min",
    }
)


def required_check(value: Any) -> dict[str, str]:
    return {"status": "ok" if bool(value) else "missing"}


def internal_token_check(value: str | None) -> dict[str, str]:
    if not value:
        return {"status": "missing"}
    if value in DEFAULT_INTERNAL_API_TOKENS:
        return {
            "status": "error",
            "message": "internal API token uses a default placeholder",
        }
    return {"status": "ok"}


def marketplace_config_check(settings) -> dict[str, str]:
    if getattr(settings, "runtime_mode", "local") != "production":
        return {"status": "ok", "message": "not production mode"}

    marketplace = getattr(settings, "store_marketplace", "")
    if marketplace == "etsy":
        missing = [
            name
            for name in (
                "etsy_client_id",
                "etsy_client_secret",
                "etsy_access_token",
                "etsy_shop_id",
            )
            if not getattr(settings, name, "")
        ]
        if getattr(settings, "etsy_listing_state", "draft") == "active":
            if not getattr(settings, "etsy_taxonomy_id", 0):
                missing.append("etsy_taxonomy_id")
            if not getattr(settings, "etsy_shipping_profile_id", 0):
                missing.append("etsy_shipping_profile_id")
    elif marketplace == "printify":
        missing = [
            name
            for name in (
                "printify_api_key",
                "printify_shop_id",
                "printify_variant_ids",
                "printify_print_area_placeholder",
            )
            if not getattr(settings, name, "")
        ]
    elif marketplace == "shopify":
        missing = [
            name
            for name in (
                "shopify_store_domain",
                "shopify_access_token",
                "shopify_publication_ids",
            )
            if not getattr(settings, name, "")
        ]
    else:
        missing = ["store_marketplace"]

    if missing:
        return {
            "status": "error",
            "message": f"production marketplace config missing: {', '.join(missing)}",
        }
    return {"status": "ok"}


async def check_database(database_url: str) -> dict[str, str]:
    if not database_url:
        return {"status": "missing"}

    engine = make_engine(database_url)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception as exc:
        return {
            "status": "error",
            "error_type": type(exc).__name__,
            "message": str(exc),
        }
    finally:
        await engine.dispose()


def readiness(checks: dict[str, dict[str, Any]]) -> tuple[int, dict[str, Any]]:
    ready = all(check.get("status") == "ok" for check in checks.values())
    return (
        200 if ready else 503,
        {"status": "ready" if ready else "not_ready", "checks": checks},
    )
