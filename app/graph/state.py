"""Shared state for the whole graph.

Every node receives this state and returns a partial update.
`messages` uses the add_messages reducer: new messages are appended, and a
message with an existing id replaces the old one (input_guard relies on this).
"""

from typing import Annotated, Any, Mapping, TypedDict

from langchain_core.messages import AnyMessage, HumanMessage
from langgraph.graph.message import add_messages


class SupportState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]

    # who is talking (must come from auth, never from the LLM)
    customer_id: str

    # input_guard
    blocked: bool
    block_reason: str | None
    pii_found: list[str]
    injection_score: float
    injection_suspected: bool

    # router
    intent: str          # faq | order_status | refund | complaint | other
    confidence: float
    language: str        # hinglish | en | hi

    # agents write their findings here; compose_response reads them
    retrieved_docs: list[dict]
    order_context: dict
    refund_request: dict
    approval_status: str
    escalated: bool


def new_turn_input(message: str, customer_id: str) -> dict[str, Any]:
    """Input for one conversation turn.

    The checkpointer keeps state across turns of a thread, so per-turn fields
    must be reset here. Otherwise last turn's order data could leak into this
    turn's answer.
    """
    return {
        "messages": [HumanMessage(content=message)],
        "customer_id": customer_id,
        "blocked": False,
        "block_reason": None,
        "intent": "",
        "confidence": 0.0,
        "retrieved_docs": [],
        "order_context": {},
        "refund_request": {},
        "escalated": False,
    }


def last_human_text(state: Mapping[str, Any]) -> str:
    for m in reversed(list(state.get("messages", []))):
        if isinstance(m, HumanMessage):
            return m.content if isinstance(m.content, str) else str(m.content)
    return ""