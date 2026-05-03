from pod.workflows.state import ListingState
from pod.workflows.graph import build_graph
from pod.contracts.hermes import HermesOutput
from pod.workflows.nodes import (
    design_brief_node,
    research_node,
    route_after_hermes_node,
    seo_node,
)


def test_graph_compiles():
    graph = build_graph()
    assert graph is not None


def test_initial_state_shape():
    state = ListingState(
        concept_id="c1", store_id="s1", current_state="concept_ingested"
    )
    assert state["current_state"] == "concept_ingested"
    assert state["concept_id"] == "c1"


def _hermes_output(result: dict, escalation_recommended: bool = False) -> HermesOutput:
    return HermesOutput(
        result=result,
        confidence_score=0.0 if escalation_recommended else 0.9,
        tool_calls_succeeded=["concept_score"],
        tool_calls_failed=["llm_completion"] if escalation_recommended else [],
        reasoning_summary="ok",
        escalation_recommended=escalation_recommended,
        model_used="test-model",
        latency_ms=10,
        cost_usd=0.001,
    )


async def test_research_node_invokes_hermes_for_concept_research(mocker):
    invoke = mocker.patch(
        "pod.workflows.nodes.invoke",
        return_value=_hermes_output({"rank": 1, "tags": ["billable-hours"]}),
    )

    result = await research_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            correlation_id="corr-1",
            concept_data={"seed": "billable hours joke"},
        )
    )

    hermes_input = invoke.call_args.args[0]
    assert hermes_input.role == "research_coordinator"
    assert hermes_input.store_id == "store-1"
    assert hermes_input.correlation_id == "corr-1"
    assert result["concept_data"] == {"rank": 1, "tags": ["billable-hours"]}
    assert result["current_state"] == "research_complete"
    assert result["hermes_runs"][-1] == {
        "node": "research",
        "role": "research_coordinator",
        "confidence_score": 0.9,
        "escalation_recommended": False,
        "model_used": "test-model",
        "tool_calls_succeeded": ["concept_score"],
        "tool_calls_failed": [],
        "cost_usd": 0.001,
        "latency_ms": 10,
        "turns_used": 1,
    }


async def test_design_brief_node_invokes_hermes_for_design_spec(mocker):
    invoke = mocker.patch(
        "pod.workflows.nodes.invoke",
        return_value=_hermes_output({"design_spec_id": "spec-1"}),
    )

    result = await design_brief_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            correlation_id="corr-1",
            concept_data={"rank": 1},
        )
    )

    hermes_input = invoke.call_args.args[0]
    assert hermes_input.role == "design_brief_normalizer"
    assert result["design_spec"] == {"design_spec_id": "spec-1"}
    assert result["current_state"] == "design_spec_ready"
    assert result["hermes_runs"][-1]["node"] == "design_brief"


async def test_seo_node_invokes_hermes_for_listing_copy(mocker):
    invoke = mocker.patch(
        "pod.workflows.nodes.invoke",
        return_value=_hermes_output(
            {"title": "Billable Hours Mug", "tags": ["lawyer"]}
        ),
    )

    result = await seo_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            correlation_id="corr-1",
            design_spec={"design_spec_id": "spec-1"},
            rendered_asset_url="https://r2.example/render.png",
        )
    )

    hermes_input = invoke.call_args.args[0]
    assert hermes_input.role == "seo_pre_processor"
    assert result["seo_data"] == {"title": "Billable Hours Mug", "tags": ["lawyer"]}
    assert result["current_state"] == "seo_complete"
    assert result["hermes_runs"][-1]["node"] == "seo"


async def test_hermes_node_dead_letters_escalated_output(mocker):
    mocker.patch(
        "pod.workflows.nodes.invoke",
        return_value=_hermes_output(
            {"error_type": "llm_call_failed", "message": "provider timeout"},
            escalation_recommended=True,
        ),
    )

    result = await research_node(
        ListingState(
            concept_id="concept-1",
            store_id="store-1",
            correlation_id="corr-1",
            concept_data={"seed": "billable hours joke"},
        )
    )

    assert result["current_state"] == "dead_letter"
    assert result["error"] == "Hermes research_coordinator escalated: provider timeout"
    assert route_after_hermes_node(result) == "halt"
