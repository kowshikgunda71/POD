import asyncio
from typing import Any

import httpx
import structlog

from pod.adapters.telegram import TelegramClient
from pod.config import Settings

log = structlog.get_logger()


class ApprovalBot:
    def __init__(
        self,
        telegram: TelegramClient,
        approval_api_url: str,
        internal_api_token: str,
        approval_http: httpx.AsyncClient | None = None,
    ):
        self._telegram = telegram
        self._approval_api_url = approval_api_url.rstrip("/")
        self._internal_api_token = internal_api_token
        self._approval_http = approval_http or httpx.AsyncClient(timeout=10.0)

    async def dispatch_update(self, update: dict[str, Any]) -> dict[str, Any] | None:
        callback = update.get("callback_query")
        if not callback:
            return None

        callback_id = callback["id"]
        user = callback.get("from", {})
        decided_by = user.get("username") or str(user.get("id", "unknown"))
        response = await self._approval_http.post(
            f"{self._approval_api_url}/approvals/callback",
            headers={"X-Token": self._internal_api_token},
            json={
                "callback_query_id": callback_id,
                "data": callback["data"],
                "decided_by": decided_by,
            },
        )
        response.raise_for_status()
        payload = response.json()

        await self._telegram.answer_callback(
            callback_query_id=callback_id,
            text=f"Recorded: {payload['current_state']}",
        )
        log.info(
            "approval.callback.dispatched",
            concept_id=payload.get("concept_id"),
            decision=payload.get("decision"),
            current_state=payload.get("current_state"),
        )
        return payload

    async def poll_once(self, offset: int = 0) -> int:
        payload = await self._telegram.get_updates(offset=offset)
        next_offset = offset
        for update in payload.get("result", []):
            await self.dispatch_update(update)
            next_offset = max(next_offset, update["update_id"] + 1)
        return next_offset

    async def poll_forever(self, offset: int = 0, delay_seconds: float = 1.0) -> None:
        next_offset = offset
        while True:
            try:
                next_offset = await self.poll_once(next_offset)
            except Exception as exc:
                log.error("approval.bot.poll_failed", error=str(exc))
            await asyncio.sleep(delay_seconds)


def build_bot_from_settings(approval_api_url: str | None = None) -> ApprovalBot:
    settings = Settings()  # pyright: ignore[reportCallIssue]
    return ApprovalBot(
        telegram=TelegramClient(settings.telegram_bot_token),
        approval_api_url=approval_api_url or settings.approval_api_url,
        internal_api_token=settings.internal_api_token,
    )


async def run_from_settings(delay_seconds: float = 1.0) -> None:
    settings = Settings()  # pyright: ignore[reportCallIssue]
    if not settings.telegram_bot_token:
        raise RuntimeError("telegram_bot_token is required for approval bot")
    if not settings.internal_api_token:
        raise RuntimeError("internal_api_token is required for approval bot")
    await build_bot_from_settings().poll_forever(delay_seconds=delay_seconds)


def main() -> None:
    asyncio.run(run_from_settings())


if __name__ == "__main__":
    main()
