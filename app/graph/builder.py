"""Wires nodes and edges into a compiled LangGraph.

Week-1 graph (refund approval gate + execute_refund come in Week 5):

START -> input_guard -> router -> {policy_rag | order_agent | refund_agent
                                   | complaint_agent | human_handoff}
      -> compose_response -> output_guard -> END
(blocked input and out-of-scope intents jump straight to compose_response)
"""

from langgraph.graph import END, START, StateGraph

from app.graph.nodes.compose_response import compose_response
from app.graph.nodes.input_guard import input_guard
from app.graph.nodes.order_agent import order_agent
from app.graph.nodes.policy_rag import policy_rag
from app.graph.nodes.router import router
from app.graph.nodes.stubs import complaint_agent, human_handoff, output_guard, refund_agent
from app.graph.routing import route_after_guard, route_by_intent
from app.graph.state import SupportState

AGENT_NODES = ("policy_rag", "order_agent", "refund_agent", "complaint_agent", "human_handoff")


def build_graph(checkpointer=None):
    g = StateGraph(SupportState)

    g.add_node("input_guard", input_guard)
    g.add_node("router", router)
    g.add_node("policy_rag", policy_rag)
    g.add_node("order_agent", order_agent)
    g.add_node("refund_agent", refund_agent)
    g.add_node("complaint_agent", complaint_agent)
    g.add_node("human_handoff", human_handoff)
    g.add_node("compose_response", compose_response)
    g.add_node("output_guard", output_guard)

    g.add_edge(START, "input_guard")
    g.add_conditional_edges(
        "input_guard", route_after_guard, {"ok": "router", "blocked": "compose_response"}
    )
    g.add_conditional_edges(
        "router",
        route_by_intent,
        {
            "faq": "policy_rag",
            "order_status": "order_agent",
            "refund": "refund_agent",
            "complaint": "complaint_agent",
            "other": "compose_response",
            "low_confidence": "human_handoff",
        },
    )
    for node in AGENT_NODES:
        g.add_edge(node, "compose_response")
    g.add_edge("compose_response", "output_guard")
    g.add_edge("output_guard", END)

    return g.compile(checkpointer=checkpointer)