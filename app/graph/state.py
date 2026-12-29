"""Shared state for the whole graph. Every node returns a partial update."""

from typing import Annotated, Any, Mapping, TypedDict

from langchain_core.messages import AnyMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph.message import add_messages


class SupportState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    customer_id: str  # from auth, never from the LLM
    blocked: bool
    block_reason: str | None
    pii_found: list[str]
    injection_score: float
    injection_suspected: bool
    intent: str
    router_confidence: float
    language: str
    trace_tags: dict[str, str]
    retrieved_docs: list[dict]
    order_context: dict
    refund_request: dict
    approval_status: str
    complaint: dict
    ticket_id: str | None
    escalated: bool
    output_flags: list[str]


def new_turn_input(message: str, customer_id: str) -> dict[str, Any]:
    """Resets per-turn fields, so last turn's data can't leak into this one."""
    return {
        "messages": [HumanMessage(content=message)],
        "customer_id": customer_id,
        "blocked": False,
        "block_reason": None,
        "injection_suspected": False,
        "intent": "",
        "router_confidence": 0.0,
        "retrieved_docs": [],
        "order_context": {},
        "refund_request": {},
        "approval_status": "",
        "complaint": {},
        "ticket_id": None,
        "escalated": False,
        "output_flags": [],
    }


def last_human_text(state: Mapping[str, Any]) -> str:
    for m in reversed(list(state.get("messages", []))):
        if isinstance(m, HumanMessage):
            return m.content if isinstance(m.content, str) else str(m.content)
    return ""


def thread_id_from(config: RunnableConfig | None) -> str:
    return ((config or {}).get("configurable") or {}).get("thread_id", "no-thread")
