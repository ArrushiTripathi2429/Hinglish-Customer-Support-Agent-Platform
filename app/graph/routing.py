"""Pure conditional-edge functions. Return node names only."""
from __future__ import annotations

from typing import Any, Mapping, Literal


Route = Literal[
    "policy_rag",
    "order_agent",
    "refund_agent",
    "complaint_agent",
    "human_handoff",
    "compose_response",
]


def after_input_guard(state: Mapping[str, Any]) -> Route:
    if state.get("blocked"):
        return "compose_response"   # canned reply already in messages
    return "router"


def after_router(state: Mapping[str, Any]) -> Route:
    # Low confidence or injected message -> don't route to a tool-bearing agent.
    from app.config import ROUTER_CONFIDENCE_FLOOR
    if state.get("router_confidence", 0.0) < ROUTER_CONFIDENCE_FLOOR:
        return "human_handoff"

    intent = state.get("intent", "other")
    return {
        "faq": "policy_rag",
        "order_status": "order_agent",
        "refund": "refund_agent",
        "complaint": "complaint_agent",
        "other": "human_handoff",
    }.get(intent, "human_handoff")