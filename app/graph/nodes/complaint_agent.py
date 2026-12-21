"""complaint_agent: classifies the complaint and ALWAYS opens a ticket.

LLM  -> category, severity, sentiment, order_id, one-line summary
code -> final severity (angry customers are never 'low'), ticket creation,
        order-id ownership check, and whether a human must take over
severity 'high' routes to human_handoff (see route_after_complaint).
"""

import logging
from typing import Any, Literal, Mapping

from langchain_core.messages import SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel

from app.graph.state import last_human_text, thread_id_from
from app.llm.client import get_router_llm
from app.llm.loader import load_prompt
from app.tools.orders import fetch_order
from app.tools.tickets import create_ticket

logger = logging.getLogger(__name__)

HISTORY_WINDOW = 6
_SEVERITY_ORDER = ["low", "medium", "high"]


class ComplaintAnalysis(BaseModel):
    category: Literal["delivery", "product_quality", "wrong_item", "payment", "service", "other"]
    severity: Literal["low", "medium", "high"]
    sentiment: Literal["neutral", "upset", "angry"]
    order_id: str | None = None
    summary: str


def _final_severity(analysis: ComplaintAnalysis) -> str:
    severity = analysis.severity
    if analysis.sentiment == "angry" and _SEVERITY_ORDER.index(severity) < 1:
        severity = "medium"
    return severity


def complaint_agent(state: Mapping[str, Any], config: RunnableConfig) -> dict[str, Any]:
    customer_id = state.get("customer_id")
    if not customer_id:
        return {"complaint": {"severity": "high", "category": "other"}, "escalated": True}

    history = list(state["messages"])[-HISTORY_WINDOW:]
    try:
        llm = get_router_llm().with_structured_output(ComplaintAnalysis)
        analysis = llm.invoke([SystemMessage(content=load_prompt("complaint_intake_v1")), *history])
        if analysis is None:
            raise ValueError("no structured output")
        severity = _final_severity(analysis)
        category, sentiment, summary = analysis.category, analysis.sentiment, analysis.summary
        order_id = analysis.order_id
    except Exception:
        # Fail safe: do not guess, hand it to a human.
        logger.exception("complaint analysis failed")
        severity, category, sentiment = "high", "other", "neutral"
        summary, order_id = last_human_text(state), None

    # Only link an order the customer actually owns.
    order = fetch_order(customer_id, order_id) if order_id else None
    linked_order = order.order_id if order else None

    ticket = create_ticket(
        customer_id=customer_id, category=category, severity=severity, summary=summary,
        order_id=linked_order,
        dedupe_key=f"{thread_id_from(config)}:{category}:{linked_order or '-'}",
    )
    return {
        "complaint": {"category": category, "severity": severity, "sentiment": sentiment, "order_id": linked_order},
        "ticket_id": ticket["ticket_id"],
    }