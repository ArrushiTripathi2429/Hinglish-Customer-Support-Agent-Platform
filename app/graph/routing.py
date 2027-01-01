"""Pure conditional-edge functions. They only return node names."""

from typing import Any, Mapping

from app.config import ROUTER_CONFIDENCE_FLOOR


def after_input_guard(state: Mapping[str, Any]) -> str:
    return "compose_response" if state.get("blocked") else "router"


def after_router(state: Mapping[str, Any]) -> str:
    if state.get("router_confidence", 0.0) < ROUTER_CONFIDENCE_FLOOR:
        return "human_handoff"
    return {
        "greeting": "compose_response",
        "faq": "policy_rag",
        "order_status": "order_agent",
        "refund": "refund_agent",
        "complaint": "complaint_agent",
    }.get(state.get("intent", ""), "human_handoff")


def after_refund_agent(state: Mapping[str, Any]) -> str:
    request = state.get("refund_request") or {}
    if request.get("status") == "eligible":
        # anything unclear goes to human approval, never straight to payment
        return "execute_refund" if request.get("needs_approval") is False else "approval_gate"
    return "human_handoff" if state.get("escalated") else "compose_response"


def after_approval(state: Mapping[str, Any]) -> str:
    return "execute_refund" if state.get("approval_status") == "approved" else "compose_response"


def after_execute(state: Mapping[str, Any]) -> str:
    return "human_handoff" if state.get("escalated") else "compose_response"


def after_complaint(state: Mapping[str, Any]) -> str:
    severity = (state.get("complaint") or {}).get("severity")
    return "human_handoff" if severity == "high" else "compose_response"
