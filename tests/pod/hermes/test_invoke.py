import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from pod.contracts.hermes import HermesInput, HermesOutput
from pod.hermes.invoke import invoke, _ROLE_MODELS, _router


@pytest.fixture
def basic_input():
    return HermesInput(
        role="queue_triage",
        task_prompt="Check queue depths",
        store_id="store-001",
        correlation_id="corr-test",
    )


def _mock_response(content: str, model: str = "worker-ops"):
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
    with patch.object(
        _router,
        "acompletion",
        new=AsyncMock(return_value=_mock_response(content)),
    ):
        with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.001):
            result = await invoke(basic_input)
    assert isinstance(result, HermesOutput)
    assert result.model_used == "worker-ops"
    assert result.cost_usd == 0.001


@pytest.mark.asyncio
async def test_role_model_map_covers_all_roles():
    """Every AgentRole must have an entry in _ROLE_MODELS."""
    from pod.contracts.hermes import AgentRole
    import typing

    all_roles = set(typing.get_args(AgentRole))
    mapped_roles = set(_ROLE_MODELS.keys())
    missing = all_roles - mapped_roles
    assert not missing, f"Roles missing from _ROLE_MODELS: {missing}"


@pytest.mark.asyncio
async def test_orchestrator_roles_use_claude_opus(basic_input):
    """operator_concierge and other orchestrator roles must route to orchestrator-primary."""
    request = HermesInput(
        role="operator_concierge",
        task_prompt="Check system health",
        store_id="store-001",
        correlation_id="corr-op",
    )
    content = '{"mode": "ops_copilot", "summary": "ok", "recommended_actions": [], "requires_human_confirmation": false, "runbook_refs": [], "concept_ids": []}'
    completion = AsyncMock(
        return_value=_mock_response(content, model="anthropic/claude-opus-4-6")
    )
    with patch.object(_router, "acompletion", new=completion):
        with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.005):
            result = await invoke(request)
    # Orchestrator tier: first call must target orchestrator-primary
    assert completion.call_args_list[0].kwargs["model"] == "orchestrator-primary"
    assert result.model_used == "anthropic/claude-opus-4-6"


@pytest.mark.asyncio
async def test_researcher_roles_use_gpt4o_mini():
    """research_coordinator must route to researcher-primary (GPT-4o-mini)."""
    request = HermesInput(
        role="research_coordinator",
        task_prompt="Score this concept",
        store_id="store-001",
        correlation_id="corr-research",
    )
    content = '{"concepts": [], "confidence_scores": [], "escalation_needed": false}'
    completion = AsyncMock(
        return_value=_mock_response(content, model="openai/gpt-4o-mini")
    )
    with patch.object(_router, "acompletion", new=completion):
        with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.0005):
            result = await invoke(request)
    assert completion.call_args_list[0].kwargs["model"] == "researcher-primary"
    assert result.model_used == "openai/gpt-4o-mini"


@pytest.mark.asyncio
async def test_invoke_fails_over_to_fallback_on_primary_errors(basic_input):
    # queue_triage → worker-ops (primary, x2) → orchestrator-fallback
    content = '{"stalled_jobs": [], "retry_candidates": [], "dlq_items": [], "recommended_actions": []}'
    completion = AsyncMock(
        side_effect=[
            RuntimeError("primary blip"),
            RuntimeError("primary still down"),
            _mock_response(content, model="anthropic/claude-sonnet-4-6"),
        ]
    )

    with patch.object(_router, "acompletion", new=completion):
        with patch("pod.hermes.invoke.asyncio.sleep", new=AsyncMock()):
            with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.0):
                result = await invoke(basic_input)

    assert result.escalation_recommended is False
    assert result.model_used == "anthropic/claude-sonnet-4-6"
    assert completion.call_args_list[0].kwargs["model"] == "worker-ops"
    assert completion.call_args_list[1].kwargs["model"] == "worker-ops"
    assert completion.call_args_list[2].kwargs["model"] == "orchestrator-fallback"
    assert result.tool_call_results[0]["tool"] == "llm_completion"
    assert result.tool_call_results[0]["result"]["recovered"] is True


@pytest.mark.asyncio
async def test_invoke_sets_escalation_when_confidence_low(basic_input):
    content = "not json at all — confidence should be low"
    with patch.object(
        _router,
        "acompletion",
        new=AsyncMock(return_value=_mock_response(content)),
    ):
        with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.0):
            result = await invoke(basic_input)
    # Non-JSON content → confidence=0.5, queue_triage threshold=0.55 → escalation
    assert result.escalation_recommended is True


@pytest.mark.asyncio
async def test_invoke_persists_audit_row_when_connection_is_supplied(basic_input):
    content = '{"stalled_jobs": [], "recommended_actions": []}'
    audit_conn = object()
    audit_writer = AsyncMock()

    with patch.object(
        _router,
        "acompletion",
        new=AsyncMock(return_value=_mock_response(content)),
    ):
        with patch("pod.hermes.invoke.litellm.completion_cost", return_value=0.001):
            with patch("pod.hermes.invoke.write_audit_row", new=audit_writer):
                await invoke(basic_input, audit_conn=audit_conn)

    audit_writer.assert_awaited_once()
    audit_row, conn = audit_writer.call_args.args
    assert conn is audit_conn
    assert audit_row.correlation_id == "corr-test"
    assert audit_row.role == "queue_triage"
    assert audit_row.model_used == "worker-ops"
    assert audit_row.tools_offered
    assert audit_row.input_tokens == 100
    assert audit_row.output_tokens == 50
    assert audit_row.cost_usd == 0.001


@pytest.mark.asyncio
async def test_invoke_returns_auditable_escalation_when_llm_call_fails(basic_input):
    audit_conn = object()
    audit_writer = AsyncMock()

    with patch.object(
        _router,
        "acompletion",
        new=AsyncMock(side_effect=RuntimeError("provider timeout")),
    ):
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
    class FakeOperatorSettings:
        internal_api_token = "test-token"
        approval_api_url = "http://approval.test"
        workflow_runner_api_url = "http://runner.test"
        hermes_api_url = "http://hermes.test"

    async def ready_probe(_client, *, service, base_url, headers, include_latency):
        return {
            "service": service,
            "url": f"{base_url}/ready",
            "status": "up",
            "http_status": 200,
            "payload": {"status": "ready"},
            "latency_ms": 1.0 if include_latency else None,
        }

    request = HermesInput(
        role="operator_concierge",
        task_prompt="Check system health",
        store_id="store-001",
        correlation_id="corr-operator",
    )
    tool_call = _mock_tool_call("call-1", "system_health", '{"include_latency": true}')
    first = _mock_response("{}", model="openai/gpt-4o")
    first.choices[0].message.tool_calls = [tool_call]
    second = _mock_response(
        '{"mode": "ops_copilot", "summary": "healthy", "recommended_actions": [], "requires_human_confirmation": false, "runbook_refs": [], "concept_ids": []}'
    )

    with patch.object(
        _router,
        "acompletion",
        new=AsyncMock(side_effect=[first, second]),
    ):
        with patch(
            "pod.sidecar.operator_tools._load_settings",
            return_value=FakeOperatorSettings(),
        ):
            with patch("pod.sidecar.operator_tools._ready_probe", new=ready_probe):
                with patch(
                    "pod.hermes.invoke.litellm.completion_cost", return_value=0.001
                ):
                    result = await invoke(request)

    assert result.turns_used == 2
    assert result.tool_calls_succeeded == ["system_health"]
    assert result.tool_call_results[0]["stub"] is False
    assert result.tool_call_results[0]["result"]["status"] == "healthy"
    assert "latency_ms" in result.tool_call_results[0]["result"]
