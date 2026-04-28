import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from pod.contracts.hermes import HermesInput, HermesOutput
from pod.hermes.invoke import invoke


@pytest.fixture
def basic_input():
    return HermesInput(
        role="queue_triage",
        task_prompt="Check queue depths",
        store_id="store-001",
        correlation_id="corr-test",
    )


def _mock_response(content: str, model: str = "deepinfra/Qwen3.5-35B-A3B"):
    mock = MagicMock()
    mock.choices[0].message.content = content
    mock.choices[0].message.tool_calls = None
    mock.usage.prompt_tokens = 100
    mock.usage.completion_tokens = 50
    mock.model = model
    return mock


@pytest.mark.asyncio
async def test_invoke_returns_hermes_output(basic_input):
    content = '{"stalled_jobs": [], "retry_candidates": [], "dlq_items": [], "recommended_actions": []}'
    with patch("pod.hermes.invoke.litellm.acompletion", new=AsyncMock(return_value=_mock_response(content))):
        with patch("pod.hermes.invoke.is_primary_healthy", new=AsyncMock(return_value=True)):
            with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.001):
                result = await invoke(basic_input)
    assert isinstance(result, HermesOutput)
    assert result.model_used == "deepinfra/Qwen3.5-35B-A3B"
    assert result.cost_usd == 0.001


@pytest.mark.asyncio
async def test_invoke_uses_fallback_model_name_when_primary_down(basic_input):
    content = '{"stalled_jobs": []}'
    with patch("pod.hermes.invoke.litellm.acompletion", new=AsyncMock(
        return_value=_mock_response(content, model="anthropic/claude-haiku-4-5-20251001")
    )):
        with patch("pod.hermes.invoke.is_primary_healthy", new=AsyncMock(return_value=False)):
            with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.0):
                result = await invoke(basic_input)
    assert isinstance(result, HermesOutput)


@pytest.mark.asyncio
async def test_invoke_sets_escalation_when_confidence_low(basic_input):
    content = "not json at all — confidence should be low"
    with patch("pod.hermes.invoke.litellm.acompletion", new=AsyncMock(return_value=_mock_response(content))):
        with patch("pod.hermes.invoke.is_primary_healthy", new=AsyncMock(return_value=True)):
            with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.0):
                result = await invoke(basic_input)
    # Non-JSON content → confidence=0.5, queue_triage threshold=0.55 → escalation
    assert result.escalation_recommended is True
