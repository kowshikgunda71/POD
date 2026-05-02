import litellm
import structlog

log = structlog.get_logger()

# Probe the orchestrator tier (GPT-4o) — it's the highest-quality model in the stack.
# If it's down, litellm will automatically route to orchestrator-fallback (Claude Sonnet).
_PROBE_MODEL = "orchestrator-primary"


async def probe_primary() -> bool:
    try:
        await litellm.acompletion(
            model=_PROBE_MODEL,
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=1,
            timeout=10,
        )
        return True
    except Exception as exc:
        log.warning("hermes.health.probe_failed", model=_PROBE_MODEL, error=str(exc))
        return False


async def is_primary_healthy() -> bool:
    return await probe_primary()
