import httpx
import structlog

log = structlog.get_logger()


class TelegramClient:
    def __init__(self, bot_token: str):
        self._base = f"https://api.telegram.org/bot{bot_token}"
        self._http = httpx.AsyncClient(timeout=10.0)

    async def send_approval_prompt(
        self, chat_id: int, concept_id: str, design_preview_url: str
    ) -> dict:
        payload = {
            "chat_id": chat_id,
            "text": f"📋 *Approval needed*\nConcept: `{concept_id}`\nPreview: {design_preview_url}",
            "parse_mode": "Markdown",
            "reply_markup": {
                "inline_keyboard": [
                    [
                        {
                            "text": "✅ Approve",
                            "callback_data": f"approve:{concept_id}",
                        },
                        {"text": "❌ Reject", "callback_data": f"reject:{concept_id}"},
                        {"text": "🚫 Block", "callback_data": f"block:{concept_id}"},
                        {"text": "⏭ Queue", "callback_data": f"queue:{concept_id}"},
                    ]
                ]
            },
        }
        r = await self._http.post(f"{self._base}/sendMessage", json=payload)
        r.raise_for_status()
        log.info("telegram.approval.sent", concept_id=concept_id, chat_id=chat_id)
        return r.json()

    async def send_photo(self, chat_id: int, photo_url: str, caption: str) -> dict:
        r = await self._http.post(
            f"{self._base}/sendPhoto",
            json={
                "chat_id": chat_id,
                "photo": photo_url,
                "caption": caption,
            },
        )
        r.raise_for_status()
        return r.json()

    async def answer_callback(self, callback_query_id: str, text: str = "") -> dict:
        r = await self._http.post(
            f"{self._base}/answerCallbackQuery",
            json={
                "callback_query_id": callback_query_id,
                "text": text,
            },
        )
        r.raise_for_status()
        return r.json()

    async def get_updates(self, offset: int = 0) -> dict:
        r = await self._http.get(
            f"{self._base}/getUpdates", params={"offset": offset, "timeout": 30}
        )
        r.raise_for_status()
        return r.json()
