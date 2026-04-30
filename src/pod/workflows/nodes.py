import json

import structlog
from pod.contracts.hermes import HermesInput, HermesOutput
from pod.hermes.invoke import invoke
from pod.workflows.state import ListingState

log = structlog.get_logger()


def _correlation_id(state: ListingState) -> str:
    return state.get("correlation_id") or state["concept_id"]


def _append_hermes_run(state: ListingState, node: str, output: HermesOutput) -> list[dict]:
    return [
        *state.get("hermes_runs", []),
        {
            "node": node,
            "role": _NODE_ROLES[node],
            "confidence_score": output.confidence_score,
            "escalation_recommended": output.escalation_recommended,
            "model_used": output.model_used,
            "tool_calls_succeeded": output.tool_calls_succeeded,
            "tool_calls_failed": output.tool_calls_failed,
            "cost_usd": output.cost_usd,
            "latency_ms": output.latency_ms,
            "turns_used": output.turns_used,
        },
    ]


def _next_state_after_hermes(
    state: ListingState,
    node: str,
    output: HermesOutput,
    payload_key: str,
    success_state: str,
) -> ListingState:
    role = _NODE_ROLES[node]
    if output.escalation_recommended:
        message = output.result.get("message") or output.reasoning_summary
        return {
            **state,
            payload_key: output.result,
            "hermes_runs": _append_hermes_run(state, node, output),
            "current_state": "dead_letter",
            "error": f"Hermes {role} escalated: {message}",
        }

    return {
        **state,
        payload_key: output.result,
        "hermes_runs": _append_hermes_run(state, node, output),
        "current_state": success_state,
        "error": None,
    }


_NODE_ROLES = {
    "research": "research_coordinator",
    "design_brief": "design_brief_normalizer",
    "seo": "seo_pre_processor",
}


async def research_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="research", concept_id=state.get("concept_id"))
    output = await invoke(
        HermesInput(
            role="research_coordinator",
            task_prompt=json.dumps(
                {
                    "concept_id": state.get("concept_id"),
                    "concept_data": state.get("concept_data", {}),
                }
            ),
            store_id=state["store_id"],
            correlation_id=_correlation_id(state),
        )
    )
    return _next_state_after_hermes(state, "research", output, "concept_data", "research_complete")


async def design_brief_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="design_brief", concept_id=state.get("concept_id"))
    output = await invoke(
        HermesInput(
            role="design_brief_normalizer",
            task_prompt=json.dumps(
                {
                    "concept_id": state.get("concept_id"),
                    "concept_data": state.get("concept_data", {}),
                }
            ),
            store_id=state["store_id"],
            correlation_id=_correlation_id(state),
        )
    )
    return _next_state_after_hermes(state, "design_brief", output, "design_spec", "design_spec_ready")


async def render_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="render", concept_id=state.get("concept_id"))
    return {**state, "current_state": "design_rendered"}


async def seo_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="seo", concept_id=state.get("concept_id"))
    output = await invoke(
        HermesInput(
            role="seo_pre_processor",
            task_prompt=json.dumps(
                {
                    "concept_id": state.get("concept_id"),
                    "design_spec": state.get("design_spec", {}),
                    "rendered_asset_url": state.get("rendered_asset_url"),
                }
            ),
            store_id=state["store_id"],
            correlation_id=_correlation_id(state),
        )
    )
    return _next_state_after_hermes(state, "seo", output, "seo_data", "seo_complete")


def route_after_hermes_node(state: ListingState) -> str:
    if state.get("current_state") == "dead_letter":
        return "halt"
    return "continue"


async def policy_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="policy", concept_id=state.get("concept_id"))
    return {**state, "current_state": "policy_checked"}


async def approval_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="approval", concept_id=state.get("concept_id"))
    return {**state, "current_state": "approval_requested"}


async def publish_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="publish", concept_id=state.get("concept_id"))
    return {**state, "current_state": "published"}


def route_after_policy(state: ListingState) -> str:
    decision = state.get("policy_decision", {}).get("decision", "pass")
    if decision == "fail":
        return "blocked"
    return "approval"


def route_after_approval(state: ListingState) -> str:
    current = state.get("current_state")
    if current == "rejected":
        return "rejected"
    if current == "blocked":
        return "blocked"
    return "publish"
