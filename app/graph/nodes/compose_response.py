"""Writes the customer reply from what the agents found."""

import json
import logging
from typing import Any, Mapping

from langchain_core.messages import AIMessage, SystemMessage

from app.llm.client import get_answer_llm
from app.llm.loader import load_prompt

logger = logging.getLogger(__name__)

HISTORY_WINDOW = 6
FALLBACK = "Abhi jawab dene me dikkat aa rahi hai. Kripya thodi der baad dobara try karein."


def _data_block(state: Mapping[str, Any]) -> str:
    parts = {
        "policy_docs": "\n\n".join(d["text"] for d in state.get("retrieved_docs") or []),
        "order_data": state.get("order_context"),
        "refund_request": state.get("refund_request"),
        "approval_status": state.get("approval_status"),
        "complaint": state.get("complaint"),
        "context": {"escalated_to_human": True, "ticket_id": state.get("ticket_id")}
        if state.get("escalated") else {"ticket_id": state["ticket_id"]} if state.get("ticket_id") else None,
    }
    return "\n".join(
        f"<{tag}>{v if isinstance(v, str) else json.dumps(v, default=str)}</{tag}>"
        for tag, v in parts.items() if v
    )


def compose_response(state: Mapping[str, Any]) -> dict[str, Any]:
    if state.get("blocked"):
        return {}  # input_guard already added the canned reply
    system = f"{load_prompt('compose_v1')}\n\n{_data_block(state)}"
    try:
        reply = get_answer_llm().invoke(
            [SystemMessage(content=system), *list(state["messages"])[-HISTORY_WINDOW:]]
        )
        text = reply.content if isinstance(reply.content, str) else str(reply.content)
    except Exception:
        logger.exception("compose_response failed")
        text = FALLBACK
    return {"messages": [AIMessage(content=text)]}