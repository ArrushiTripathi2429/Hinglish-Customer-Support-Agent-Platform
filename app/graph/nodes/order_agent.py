"""order_agent: a small tool-calling loop (LLM picks tools, code runs them).

Security: the LLM only supplies order_id. customer_id always comes from state
(auth), so the model can never read another customer's order.
"""

import json
import logging
from typing import Any, Mapping

from langchain_core.messages import SystemMessage, ToolMessage
from pydantic import BaseModel, Field, ValidationError

from app.config import get_settings
from app.llm.client import get_answer_llm
from app.llm.loader import load_prompt
from app.tools.orders import get_order, track_shipment

logger = logging.getLogger(__name__)

HISTORY_WINDOW = 6


class GetOrder(BaseModel):
    """Fetch order details (status, amount, dates) for one order id."""

    order_id: str = Field(description="Order id such as ORD-4005, or just 4005")


class TrackShipment(BaseModel):
    """Get shipment tracking (carrier, last scan, delay in days) for one order id."""

    order_id: str = Field(description="Order id such as ORD-4005, or just 4005")


_TOOLS = {"GetOrder": (GetOrder, get_order), "TrackShipment": (TrackShipment, track_shipment)}


def _run_tool(customer_id: str, call: dict[str, Any]) -> dict[str, Any]:
    spec = _TOOLS.get(call["name"])
    if spec is None:
        return {"error": "unknown_tool"}
    schema, fn = spec
    try:
        args = schema(**call["args"])  # extra keys (e.g. a made-up customer_id) are dropped
    except ValidationError:
        return {"error": "invalid_arguments"}
    return fn(customer_id, args.order_id)


def order_agent(state: Mapping[str, Any]) -> dict[str, Any]:
    customer_id = state.get("customer_id")
    if not customer_id:
        return {"order_context": {"error": "missing_customer_id"}}

    collected: dict[str, Any] = {}
    msgs = [
        SystemMessage(content=load_prompt("order_agent_v1")),
        *list(state["messages"])[-HISTORY_WINDOW:],
    ]
    try:
        llm = get_answer_llm().bind_tools([GetOrder, TrackShipment])
        for _ in range(get_settings().order_agent_max_steps):
            ai = llm.invoke(msgs)
            msgs.append(ai)
            if not ai.tool_calls:
                break
            for call in ai.tool_calls:
                result = _run_tool(customer_id, call)
                key = f"{call['name']}:{call['args'].get('order_id', '?')}"
                collected[key] = result
                msgs.append(
                    ToolMessage(content=json.dumps(result, default=str), tool_call_id=call["id"])
                )
    except Exception:
        logger.exception("order_agent failed")
        collected["error"] = "agent_failure"
    return {"order_context": collected}