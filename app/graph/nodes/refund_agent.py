"""refund_agent: turns a chat message into a refund PROPOSAL. It never pays.

Split of responsibilities (the important idea of this node):
    LLM  -> extracts order_id and reason from messy Hinglish (the only LLM job)
    code -> decides eligibility, amount and whether a human must approve
    graph-> approval_gate (human) and execute_refund (the only node that pays)

Writes state['refund_request'] with one of these statuses:
    needs_info    order_id or reason still missing, compose_response asks for it
    not_eligible  rules said no (message explains why, in plain language)
    eligible      proposal ready; needs_approval tells the graph where to go next
    error         extraction failed; escalated to a human
"""

import logging
from typing import Any, Literal, Mapping

from langchain_core.messages import SystemMessage
from pydantic import BaseModel, Field

from app.llm.client import get_router_llm
from app.llm.loader import load_prompt
from app.tools.orders import normalize_order_id
from app.tools.refunds import approval_required, check_refund_eligibility

logger = logging.getLogger(__name__)

HISTORY_WINDOW = 6


class RefundIntake(BaseModel):
    order_id: str | None = Field(default=None, description="Order id mentioned by the customer, else null")
    reason: Literal["damaged", "wrong_item", "not_delivered", "other"] | None = Field(
        default=None, description="Why the customer wants a refund, else null"
    )


def refund_agent(state: Mapping[str, Any]) -> dict[str, Any]:
    customer_id = state.get("customer_id")
    if not customer_id:
        return {"refund_request": {"status": "error", "code": "missing_customer_id"}, "escalated": True}

    history = list(state["messages"])[-HISTORY_WINDOW:]
    try:
        llm = get_router_llm().with_structured_output(RefundIntake)
        intake = llm.invoke([SystemMessage(content=load_prompt("refund_intake_v1")), *history])
        if intake is None:
            raise ValueError("no structured output")
    except Exception:
        logger.exception("refund intake failed")
        return {"refund_request": {"status": "error", "code": "intake_failed"}, "escalated": True}

    missing = [name for name, value in (("order_id", intake.order_id), ("reason", intake.reason)) if not value]
    if missing:
        return {"refund_request": {"status": "needs_info", "missing": missing}}

    elig = check_refund_eligibility(customer_id, intake.order_id, intake.reason)
    if not elig["eligible"]:
        return {
            "refund_request": {
                "status": "not_eligible",
                "order_id": normalize_order_id(intake.order_id),
                "reason": intake.reason,
                "code": elig["code"],
                "message": elig["message"],
            },
            "escalated": bool(elig.get("escalate")),
        }

    return {
        "refund_request": {
            "status": "eligible",
            "order_id": elig["order_id"],
            "reason": elig["reason"],
            "amount": elig["amount"],
            "needs_evidence": elig["needs_evidence"],
            "needs_approval": approval_required(elig["reason"], elig["amount"]),
        }
    }