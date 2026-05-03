from langgraph.graph import StateGraph, END

from pod.workflows.state import ListingState
from pod.workflows.nodes import (
    research_node,
    design_brief_node,
    render_node,
    seo_node,
    policy_node,
    audit_node,
    approval_node,
    publish_node,
    route_after_hermes_node,
    route_after_policy,
    route_after_audit,
    route_after_approval,
)


def build_graph(checkpointer=None):
    g = StateGraph(ListingState)

    g.add_node("research", research_node)
    g.add_node("design_brief", design_brief_node)
    g.add_node("render", render_node)
    g.add_node("seo", seo_node)
    g.add_node("policy", policy_node)
    g.add_node("audit", audit_node)
    g.add_node("approval", approval_node)
    g.add_node("publish", publish_node)

    g.set_entry_point("research")
    g.add_conditional_edges(
        "research",
        route_after_hermes_node,
        {
            "continue": "design_brief",
            "halt": END,
        },
    )
    g.add_conditional_edges(
        "design_brief",
        route_after_hermes_node,
        {
            "continue": "render",
            "halt": END,
        },
    )
    g.add_edge("render", "seo")
    g.add_conditional_edges(
        "seo",
        route_after_hermes_node,
        {
            "continue": "policy",
            "halt": END,
        },
    )
    g.add_conditional_edges(
        "policy",
        route_after_policy,
        {
            "audit": "audit",
            "blocked": END,
        },
    )
    g.add_conditional_edges(
        "audit",
        route_after_audit,
        {
            "approval": "approval",
            "blocked": END,
            "halt": END,
        },
    )
    g.add_conditional_edges(
        "approval",
        route_after_approval,
        {
            "publish": "publish",
            "rejected": END,
            "blocked": END,
        },
    )
    g.add_edge("publish", END)

    compile_kwargs = {}
    if checkpointer is not None:
        compile_kwargs = {
            "checkpointer": checkpointer,
            "interrupt_before": ["publish"],
        }

    return g.compile(**compile_kwargs)
