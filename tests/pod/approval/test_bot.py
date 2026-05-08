import pytest

from pod.approval.bot import ApprovalBot, build_bot_from_settings, run_from_settings


class FakeResponse:
    def __init__(self, payload: dict):
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


class FakeApprovalHttp:
    def __init__(self):
        self.posts: list[dict] = []

    async def post(self, url: str, headers: dict, json: dict) -> FakeResponse:
        self.posts.append({"url": url, "headers": headers, "json": json})
        return FakeResponse(
            {
                "concept_id": "concept-1",
                "decision": "approve",
                "current_state": "approved",
            }
        )


class FakeTelegram:
    def __init__(self):
        self.answers: list[dict] = []

    async def answer_callback(self, callback_query_id: str, text: str = "") -> dict:
        self.answers.append({"callback_query_id": callback_query_id, "text": text})
        return {"ok": True}


@pytest.mark.asyncio
async def test_dispatch_callback_update_posts_decision_to_approval_api():
    approval_http = FakeApprovalHttp()
    telegram = FakeTelegram()
    bot = ApprovalBot(
        telegram=telegram,
        approval_api_url="http://approval.local",
        internal_api_token="test-token",
        approval_http=approval_http,
    )

    result = await bot.dispatch_update(
        {
            "callback_query": {
                "id": "cb-1",
                "data": "approve:concept-1",
                "from": {"username": "daisy"},
            }
        }
    )

    assert result == {
        "concept_id": "concept-1",
        "decision": "approve",
        "current_state": "approved",
    }
    assert approval_http.posts == [
        {
            "url": "http://approval.local/approvals/callback",
            "headers": {"X-Token": "test-token"},
            "json": {
                "callback_query_id": "cb-1",
                "data": "approve:concept-1",
                "decided_by": "daisy",
            },
        }
    ]
    assert telegram.answers == [
        {"callback_query_id": "cb-1", "text": "Recorded: approved"}
    ]


@pytest.mark.asyncio
async def test_dispatch_update_ignores_non_callback_updates():
    bot = ApprovalBot(
        telegram=FakeTelegram(),
        approval_api_url="http://approval.local",
        internal_api_token="test-token",
        approval_http=FakeApprovalHttp(),
    )

    assert await bot.dispatch_update({"message": {"text": "/start"}}) is None


def test_build_bot_from_settings_uses_configured_approval_url(mocker):
    class FakeSettings:
        telegram_bot_token = "telegram-token"
        approval_api_url = "http://app:8000"
        internal_api_token = "internal-token"

    telegram_client = mocker.patch("pod.approval.bot.TelegramClient")
    mocker.patch("pod.approval.bot.Settings", return_value=FakeSettings())

    bot = build_bot_from_settings()

    telegram_client.assert_called_once_with("telegram-token")
    assert bot._approval_api_url == "http://app:8000"
    assert bot._internal_api_token == "internal-token"


@pytest.mark.asyncio
async def test_run_from_settings_requires_telegram_token(mocker):
    class FakeSettings:
        telegram_bot_token = ""
        approval_api_url = "http://app:8000"
        internal_api_token = "internal-token"

    mocker.patch("pod.approval.bot.Settings", return_value=FakeSettings())

    with pytest.raises(RuntimeError, match="telegram_bot_token is required"):
        await run_from_settings()


@pytest.mark.asyncio
async def test_run_from_settings_polls_forever(mocker):
    class FakeSettings:
        telegram_bot_token = "telegram-token"
        approval_api_url = "http://app:8000"
        internal_api_token = "internal-token"

    bot = mocker.AsyncMock()
    build_bot = mocker.patch("pod.approval.bot.build_bot_from_settings")
    build_bot.return_value = bot
    mocker.patch("pod.approval.bot.Settings", return_value=FakeSettings())

    await run_from_settings(delay_seconds=0.25)

    bot.poll_forever.assert_awaited_once_with(delay_seconds=0.25)
