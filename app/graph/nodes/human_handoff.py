"""human_handoff: makes sure a human will see this conversation.

Reached from: router (low confidence), complaint_agent (high severity),
refund_agent / execute_refund (anything marked escalated).
If a ticket already exists it is escalated, otherwise one is created.
"""

import logging
from typing import Any, Mapping

from langchain_core.runnables import RunnableConfig

from app.graph.state import last_human_text, thread_id_from
from app.tools.tickets import create_ticket, escalate_ticket

logger = logging.getLogger(__name__)


def human_handoff(state: Mapping[str, Any], config: RunnableConfig) -> dict[str, Any]:
    customer_id = state.get("customer_id")
    ticket_id = state.get("ticket_id")
    if not customer_id:
        return {"escalated": True}

    try:
        if not ticket_id:
            category = (
                (state.get("complaint") or {}).get("category")
                or ("refund" if state.get("refund_request") else "unclassified")
            )
            ticket = create_ticket(
                customer_id=customer_id, category=category, severity="medium",
                summary=last_human_text(state),
                dedupe_key=f"{thread_id_from(config)}:handoff",
            )
            ticket_id = ticket["ticket_id"]
        escalate_ticket(customer_id, ticket_id)
    except Exception:
        # Never lose the escalation flag, even if the ticket system is down.
        logger.exception("human_handoff could not write ticket")
    return {"escalated": True, "ticket_id": ticket_id}