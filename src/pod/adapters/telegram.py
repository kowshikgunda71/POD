from typing import Any

import httpx
import structlog

log = structlog.get_logger()


def _display(value: Any, fallback: str = "Not set") -> str:
    if value in (None, "", [], {}):
        return fallback
    if isinstance(value, list | tuple | set):
        return ", ".join(str(item) for item in value if item) or fallback
    return str(value)


def _review_prompt_text(
    *, concept_id: str, design_preview_url: str, review_packet: dict | None
) -> str:
    if not review_packet:
        return f"Approval needed\nConcept: {concept_id}\nPreview: {design_preview_url}"

    preview_url = review_packet.get("preview_url") or design_preview_url
    recommendation = _display(review_packet.get("recommended_action_label"), "Review")
    rationale = _display(review_packet.get("recommendation_rationale"), "")
    risks = _display(review_packet.get("risks"), "none")

    lines = [
        "Approval needed",
        f"Concept: {concept_id}",
        f"Title: {_display(review_packet.get('listing_title'))}",
        (
            "Product: "
            f"{_display(review_packet.get('product_type'))} | "
            f"Price: {_display(review_packet.get('price_display'))}"
        ),
        f"Marketplace: {_display(review_packet.get('marketplace_target'))}",
        f"Mode: {_display(review_packet.get('runtime_mode'))}",
        f"Publish effect: {_display(review_packet.get('publish_effect'))}",
        f"External mutation: {_display(review_packet.get('external_mutation'))}",
        f"Policy: {_display(review_packet.get('policy_decision'))}",
        f"Audit: {_display(review_packet.get('audit_readiness'))}",
        f"Evidence: {_display(review_packet.get('evidence_readiness'))}",
        f"Risks: {risks}",
        f"Recommendation: {recommendation}",
    ]
    if rationale:
        lines.append(f"Why: {rationale}")
    lines.extend(
        [
            f"Preview: {preview_url}",
            f"Tags: {_display(review_packet.get('tags'))}",
        ]
    )
    return "\n".join(lines)


class TelegramClient:
    def __init__(self, bot_token: str):
        self._base = f"https://api.telegram.org/bot{bot_token}"
        self._http = httpx.AsyncClient(timeout=10.0)

    async def send_approval_prompt(
        self,
        chat_id: int,
        concept_id: str,
        design_preview_url: str,
        review_packet: dict | None = None,
    ) -> dict:
        payload = {
            "chat_id": chat_id,
            "text": _review_prompt_text(
                concept_id=concept_id,
                design_preview_url=design_preview_url,
                review_packet=review_packet,
            ),
            "reply_markup": {
                "inline_keyboard": [
                    [
                        {
                            "text": "Approve",
                            "callback_data": f"approve:{concept_id}",
                        },
                        {
                            "text": "Needs edits",
                            "callback_data": f"needs_edits:{concept_id}",
                        },
                    ],
                    [
                        {"text": "Reject", "callback_data": f"reject:{concept_id}"},
                        {"text": "Block", "callback_data": f"block:{concept_id}"},
                    ],
                    [
                        {"text": "Snooze", "callback_data": f"snooze:{concept_id}"},
                    ],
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
