from pod.workflows.state import ListingState
from pod.workflows.graph import build_graph


def test_graph_compiles():
    graph = build_graph()
    assert graph is not None


def test_initial_state_shape():
    state = ListingState(concept_id="c1", store_id="s1", current_state="concept_ingested")
    assert state["current_state"] == "concept_ingested"
    assert state["concept_id"] == "c1"
