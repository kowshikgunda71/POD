import structlog
from pod.workflows.state import ListingState

log = structlog.get_logger()


async def research_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="research", concept_id=state.get("concept_id"))
    return {**state, "current_state": "research_complete"}


async def design_brief_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="design_brief", concept_id=state.get("concept_id"))
    return {**state, "current_state": "design_spec_ready"}


async def render_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="render", concept_id=state.get("concept_id"))
    return {**state, "current_state": "design_rendered"}


async def seo_node(state: ListingState) -> ListingState:
    log.info("workflow.node", node="seo", concept_id=state.get("concept_id"))
    return {**state, "current_state": "seo_complete"}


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
