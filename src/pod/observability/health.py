from typing import Any

from sqlalchemy import text

from pod.db import make_engine


def required_check(value: Any) -> dict[str, str]:
    return {"status": "ok" if bool(value) else "missing"}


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
