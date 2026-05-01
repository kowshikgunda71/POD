import litellm
import structlog

log = structlog.get_logger()


async def probe_primary() -> bool:
    try:
        await litellm.acompletion(
            model="hermes-primary",
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=1,
            timeout=10,
        )
        return True
    except Exception as exc:
        log.warning("hermes.health.probe_failed", error=str(exc))
        return False


async def is_primary_healthy() -> bool:
    return await probe_primary()
