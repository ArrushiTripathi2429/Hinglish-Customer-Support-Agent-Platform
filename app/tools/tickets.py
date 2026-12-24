import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.models import Ticket
from app.db.session import get_session


def _find(dedupe_key: str) -> Ticket | None:
    with get_session() as s:
        return s.scalar(select(Ticket).where(Ticket.dedupe_key == dedupe_key))


def create_ticket(customer_id: str, category: str, severity: str, summary: str,
                  order_id: str | None = None, dedupe_key: str | None = None) -> dict:
    key = dedupe_key or uuid.uuid4().hex
    existing = _find(key)
    if existing:
        return {"ticket_id": existing.ticket_id, "duplicate": True}
    ticket = Ticket(ticket_id=f"TKT-{uuid.uuid4().hex[:8].upper()}", customer_id=customer_id,
                    category=category, severity=severity, summary=summary[:500],
                    order_id=order_id, dedupe_key=key)
    try:
        with get_session() as s:
            s.add(ticket)
    except IntegrityError:
        return {"ticket_id": _find(key).ticket_id, "duplicate": True}
    return {"ticket_id": ticket.ticket_id, "duplicate": False}


def escalate_ticket(customer_id: str, ticket_id: str) -> bool:
    with get_session() as s:
        ticket = s.get(Ticket, ticket_id)
        if not ticket or ticket.customer_id != customer_id:
            return False
        ticket.status = "escalated"
    return True