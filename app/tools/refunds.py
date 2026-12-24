"""Every refund rule lives here. No LLM involved."""

from datetime import date

from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.db.models import RefundRecord
from app.db.session import get_session
from app.tools.orders import fetch_order

EVIDENCE_REASONS = {"damaged", "wrong_item"}


def _no(code: str, message: str, escalate: bool = False) -> dict:
    return {"eligible": False, "code": code, "message": message, "escalate": escalate}


def _key(order_id: str) -> str:
    return f"refund:{order_id}"  # one full refund per order


def check_refund_eligibility(customer_id: str, order_id: str, reason: str) -> dict:
    order = fetch_order(customer_id, order_id)
    if not order:
        return _no("order_not_found", "Ye order aapke account me nahi mila.")
    with get_session() as s:
        if s.get(RefundRecord, _key(order.order_id)):
            return _no("already_refunded", "Is order ka refund pehle hi ho chuka hai.")

    if reason in EVIDENCE_REASONS:
        if order.status != "delivered" or not order.delivered_on:
            return _no("not_delivered_yet", "Order abhi deliver nahi hua hai.")
        if (date.today() - order.delivered_on).days > get_settings().refund_window_days:
            return _no("window_expired", "Refund ki time limit nikal chuki hai.")
    elif reason == "not_delivered":
        if order.status == "delivered":
            return _no("marked_delivered", "System me order delivered hai, team check karegi.", escalate=True)
        if date.today() <= order.expected_delivery:
            return _no("not_late", "Order abhi expected date ke andar hai.")
    else:
        return _no("manual_review", "Is request ko support team dekhegi.", escalate=True)

    return {
        "eligible": True, "order_id": order.order_id, "reason": reason,
        "amount": order.total_amount_inr, "needs_evidence": reason in EVIDENCE_REASONS,
    }


def approval_required(reason: str, amount: int) -> bool:
    return reason in EVIDENCE_REASONS or amount > get_settings().approval_threshold_inr


def initiate_refund(customer_id: str, order_id: str, reason: str, amount: int) -> dict:
    """The only place money 'moves'. Re-checks everything; safe to call twice."""
    order = fetch_order(customer_id, order_id)
    if order:
        with get_session() as s:
            done = s.get(RefundRecord, _key(order.order_id))
        if done:
            return {"status": "processed", "amount": done.amount_inr, "duplicate": True}
    elig = check_refund_eligibility(customer_id, order_id, reason)
    if not elig["eligible"]:
        return {"status": "rejected", "code": elig["code"]}
    if amount != elig["amount"]:
        return {"status": "rejected", "code": "amount_mismatch"}
    try:
        with get_session() as s:
            s.add(RefundRecord(idempotency_key=_key(elig["order_id"]), order_id=elig["order_id"],
                               customer_id=customer_id, amount_inr=amount, reason=reason))
    except IntegrityError:  # another request won the race
        return {"status": "processed", "amount": amount, "duplicate": True}
    return {"status": "processed", "amount": amount, "duplicate": False}