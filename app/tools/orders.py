"""Order lookups. Every read is scoped to the customer."""

import re
from datetime import date

from app.db.models import Order
from app.db.session import get_session

_ORDER_ID = re.compile(r"(?:ORD)?[-\s#]*(\d+)", re.I)


def normalize_order_id(raw: str) -> str:
    text = (raw or "").strip()
    m = _ORDER_ID.fullmatch(text)
    return f"ORD-{m.group(1)}" if m else text.upper()


def fetch_order(customer_id: str, order_id: str) -> Order | None:
    with get_session() as s:
        order = s.get(Order, normalize_order_id(order_id))
    # someone else's order looks exactly like a missing one
    return order if order and order.customer_id == customer_id else None


def get_order(customer_id: str, order_id: str) -> dict:
    o = fetch_order(customer_id, order_id)
    if not o:
        return {"error": "order_not_found"}
    return {
        "order_id": o.order_id, "item": o.item, "status": o.status,
        "total_amount_inr": o.total_amount_inr,
        "expected_delivery": o.expected_delivery.isoformat(),
        "delivered_on": o.delivered_on.isoformat() if o.delivered_on else None,
    }


def track_shipment(customer_id: str, order_id: str) -> dict:
    o = fetch_order(customer_id, order_id)
    if not o:
        return {"error": "order_not_found"}
    end = o.delivered_on or date.today()
    return {
        "order_id": o.order_id, "status": o.status, "carrier": o.carrier,
        "last_scan": o.last_scan, "delay_days": max(0, (end - o.expected_delivery).days),
    }