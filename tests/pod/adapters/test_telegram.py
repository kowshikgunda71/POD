import json

import httpx
import pytest
import respx

from pod.adapters.telegram import TelegramClient


@pytest.mark.asyncio
async def test_send_approval_prompt_includes_review_packet_and_needs_edits_button():
    with respx.mock:
        route = respx.post(
            "https://api.telegram.org/bottelegram-token/sendMessage"
        ).mock(return_value=httpx.Response(200, json={"ok": True}))

        client = TelegramClient("telegram-token")
        try:
            await client.send_approval_prompt(
                chat_id=12345,
                concept_id="concept-1",
                design_preview_url="https://r2.example/fallback.png",
                review_packet={
                    "listing_title": "Billable Hours Mug",
                    "product_type": "mug",
                    "price_display": "$18.00",
                    "marketplace_target": "etsy",
                    "policy_decision": "pass",
                    "audit_readiness": "approve_ready",
                    "evidence_readiness": "ready",
                    "runtime_mode": "production",
                    "publish_effect": "etsy_draft",
                    "external_mutation": True,
                    "risks": [],
                    "recommended_action_label": "Approve",
                    "recommendation_rationale": "No blocking risks found.",
                    "preview_url": "https://r2.example/preview.png",
                    "tags": ["lawyer", "coffee"],
                },
            )
        finally:
            await client._http.aclose()

    payload = json.loads(route.calls[0].request.content)
    assert payload["chat_id"] == 12345
    assert "parse_mode" not in payload
    assert "Title: Billable Hours Mug" in payload["text"]
    assert "Evidence: ready" in payload["text"]
    assert "Mode: production" in payload["text"]
    assert "Publish effect: etsy_draft" in payload["text"]
    assert "External mutation: True" in payload["text"]
    assert "Risks: none" in payload["text"]
    assert payload["reply_markup"]["inline_keyboard"][0][1] == {
        "text": "Needs edits",
        "callback_data": "needs_edits:concept-1",
    }
