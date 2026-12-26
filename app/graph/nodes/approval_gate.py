"""Pauses the graph until a human decides. Resume with Command(resume={"approved": True})."""

from typing import Any, Mapping

from langgraph.types import interrupt


def approval_gate(state: Mapping[str, Any]) -> dict[str, Any]:
    # the node re-runs from the top on resume, so no side effects before interrupt()
    request = state["refund_request"]
    decision = interrupt({
        "customer_id": state.get("customer_id"),
        **{k: request.get(k) for k in ("order_id", "reason", "amount", "needs_evidence")},
    })
    if isinstance(decision, dict) and decision.get("approved") is True:
        return {"approval_status": "approved"}
    return {"approval_status": "rejected", "refund_request": {**request, "status": "rejected"}}