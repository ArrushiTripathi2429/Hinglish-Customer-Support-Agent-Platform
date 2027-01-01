"""Wires nodes and edges. A checkpointer is required for the approval pause."""

from langgraph.graph import END, START, StateGraph

from app.graph import routing
from app.graph.nodes.approval_gate import approval_gate
from app.graph.nodes.complaint_agent import complaint_agent
from app.graph.nodes.compose_response import compose_response
from app.graph.nodes.execute_refund import execute_refund
from app.graph.nodes.human_handoff import human_handoff
from app.graph.nodes.input_guard import input_guard
from app.graph.nodes.order_agent import order_agent
from app.graph.nodes.output_guard import output_guard
from app.graph.nodes.policy_rag import policy_rag
from app.graph.nodes.refund_agent import refund_agent
from app.graph.nodes.router import router
from app.graph.state import SupportState


def build_graph(checkpointer=None):
    g = StateGraph(SupportState)
    for node in (input_guard, router, policy_rag, order_agent, refund_agent, approval_gate,
                 execute_refund, complaint_agent, human_handoff, compose_response, output_guard):
        g.add_node(node.__name__, node)

    g.add_edge(START, "input_guard")
    g.add_conditional_edges("input_guard", routing.after_input_guard, ["router", "compose_response"])
    g.add_conditional_edges("router", routing.after_router, [
        "policy_rag", "order_agent", "refund_agent", "complaint_agent", "human_handoff",
        "compose_response"])
    g.add_conditional_edges("refund_agent", routing.after_refund_agent, [
        "approval_gate", "execute_refund", "human_handoff", "compose_response"])
    g.add_conditional_edges("approval_gate", routing.after_approval, ["execute_refund", "compose_response"])
    g.add_conditional_edges("execute_refund", routing.after_execute, ["human_handoff", "compose_response"])
    g.add_conditional_edges("complaint_agent", routing.after_complaint, ["human_handoff", "compose_response"])
    for name in ("policy_rag", "order_agent", "human_handoff"):
        g.add_edge(name, "compose_response")
    g.add_edge("compose_response", "output_guard")
    g.add_edge("output_guard", END)
    return g.compile(checkpointer=checkpointer)
