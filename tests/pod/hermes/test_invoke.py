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


def _mock_tool_call(call_id: str, name: str, arguments: str):
    tool_call = MagicMock()
    tool_call.id = call_id
    tool_call.function.name = name
    tool_call.function.arguments = arguments
    tool_call.model_dump.return_value = {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }
    return tool_call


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
async def test_invoke_fails_over_to_fallback_when_primary_completion_fails(basic_input):
    content = '{"stalled_jobs": [], "retry_candidates": [], "dlq_items": [], "recommended_actions": []}'
    completion = AsyncMock(side_effect=[
        RuntimeError("primary blip"),
        RuntimeError("primary still down"),
        _mock_response(content, model="anthropic/claude-haiku-4-5-20251001"),
    ])

    with patch("pod.hermes.invoke.litellm.acompletion", new=completion):
        with patch("pod.hermes.invoke.is_primary_healthy", new=AsyncMock(return_value=True)):
            with patch("pod.hermes.invoke.asyncio.sleep", new=AsyncMock()):
                with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.0):
                    result = await invoke(basic_input)

    assert result.escalation_recommended is False
    assert result.model_used == "anthropic/claude-haiku-4-5-20251001"
    assert completion.call_args_list[0].kwargs["model"] == "hermes-primary"
    assert completion.call_args_list[1].kwargs["model"] == "hermes-primary"
    assert completion.call_args_list[2].kwargs["model"] == "hermes-fallback-1"
    assert result.tool_call_results[0]["tool"] == "llm_completion"
    assert result.tool_call_results[0]["result"]["recovered"] is True


@pytest.mark.asyncio
async def test_invoke_sets_escalation_when_confidence_low(basic_input):
    content = "not json at all — confidence should be low"
    with patch("pod.hermes.invoke.litellm.acompletion", new=AsyncMock(return_value=_mock_response(content))):
        with patch("pod.hermes.invoke.is_primary_healthy", new=AsyncMock(return_value=True)):
            with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.0):
                result = await invoke(basic_input)
    # Non-JSON content → confidence=0.5, queue_triage threshold=0.55 → escalation
    assert result.escalation_recommended is True


@pytest.mark.asyncio
async def test_invoke_persists_audit_row_when_connection_is_supplied(basic_input):
    content = '{"stalled_jobs": [], "recommended_actions": []}'
    audit_conn = object()
    audit_writer = AsyncMock()

    with patch("pod.hermes.invoke.litellm.acompletion", new=AsyncMock(return_value=_mock_response(content))):
        with patch("pod.hermes.invoke.is_primary_healthy", new=AsyncMock(return_value=True)):
            with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.001):
                with patch("pod.hermes.invoke.write_audit_row", new=audit_writer):
                    await invoke(basic_input, audit_conn=audit_conn)

    audit_writer.assert_awaited_once()
    audit_row, conn = audit_writer.call_args.args
    assert conn is audit_conn
    assert audit_row.correlation_id == "corr-test"
    assert audit_row.role == "queue_triage"
    assert audit_row.model_used == "deepinfra/Qwen3.5-35B-A3B"
    assert audit_row.tools_offered
    assert audit_row.input_tokens == 100
    assert audit_row.output_tokens == 50
    assert audit_row.cost_usd == 0.001


@pytest.mark.asyncio
async def test_invoke_returns_auditable_escalation_when_llm_call_fails(basic_input):
    audit_conn = object()
    audit_writer = AsyncMock()

    with patch("pod.hermes.invoke.litellm.acompletion", new=AsyncMock(side_effect=RuntimeError("provider timeout"))):
        with patch("pod.hermes.invoke.is_primary_healthy", new=AsyncMock(return_value=True)):
            with patch("pod.hermes.invoke.asyncio.sleep", new=AsyncMock()):
                with patch("pod.hermes.invoke.write_audit_row", new=audit_writer):
                    result = await invoke(basic_input, audit_conn=audit_conn)

    assert result.escalation_recommended is True
    assert result.confidence_score == 0.0
    assert result.result["error_type"] == "llm_call_failed"
    assert "provider timeout" in result.result["message"]
    assert result.tool_calls_failed == ["llm_completion"]

    audit_writer.assert_awaited_once()
    audit_row, conn = audit_writer.call_args.args
    assert conn is audit_conn
    assert audit_row.escalation_recommended is True
    assert audit_row.tools_failed == ["llm_completion"]
    assert audit_row.confidence_score == 0.0


@pytest.mark.asyncio
async def test_operator_concierge_uses_shared_sidecar_tool_handlers():
    request = HermesInput(
        role="operator_concierge",
        task_prompt="Check system health",
        store_id="store-001",
        correlation_id="corr-operator",
    )
    tool_call = _mock_tool_call("call-1", "system_health", '{"include_latency": true}')
    first = _mock_response("{}", model="deepinfra/Qwen3.5-35B-A3B")
    first.choices[0].message.tool_calls = [tool_call]
    second = _mock_response('{"mode": "ops_copilot", "summary": "healthy"}')

    with patch("pod.hermes.invoke.litellm.acompletion", new=AsyncMock(side_effect=[first, second])):
        with patch("pod.hermes.invoke.is_primary_healthy", new=AsyncMock(return_value=True)):
            with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.001):
                result = await invoke(request)

    assert result.turns_used == 2
    assert result.tool_calls_succeeded == ["system_health"]
    assert result.tool_call_results[0]["stub"] is False
    assert result.tool_call_results[0]["result"]["status"] == "healthy"
    assert "latency_ms" in result.tool_call_results[0]["result"]
