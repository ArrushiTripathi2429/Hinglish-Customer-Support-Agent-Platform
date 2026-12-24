import pytest

from app.tools.orders import get_order, normalize_order_id
from app.tools.refunds import approval_required, check_refund_eligibility, initiate_refund
from app.tools.tickets import create_ticket, escalate_ticket
from evals.fixtures import use_eval_db


@pytest.fixture(autouse=True)
def db(tmp_path):
    use_eval_db(tmp_path / "t.db")


def test_ownership_and_ids():
    assert normalize_order_id("5001") == normalize_order_id("ord 5001") == "ORD-5001"
    assert get_order("CUST-1", "5008") == {"error": "order_not_found"}


@pytest.mark.parametrize("order,reason,code", [
    ("5005", "not_delivered", "not_late"),
    ("5006", "damaged", "window_expired"),
    ("5008", "damaged", "order_not_found"),
    ("5001", "other", "manual_review"),
])
def test_rejections(order, reason, code):
    assert check_refund_eligibility("CUST-1", order, reason)["code"] == code


def test_approval_rules():
    assert approval_required("damaged", 100)
    assert approval_required("not_delivered", 3500)
    assert not approval_required("not_delivered", 499)


def test_refund_is_idempotent_and_checks_amount():
    assert initiate_refund("CUST-1", "5003", "not_delivered", 9999)["code"] == "amount_mismatch"
    assert initiate_refund("CUST-1", "5003", "not_delivered", 499)["duplicate"] is False
    assert initiate_refund("CUST-1", "5003", "not_delivered", 499)["duplicate"] is True


def test_ticket_dedupe_and_escalate():
    a = create_ticket("CUST-1", "service", "low", "x", dedupe_key="k")
    b = create_ticket("CUST-1", "service", "low", "x", dedupe_key="k")
    assert a["ticket_id"] == b["ticket_id"]
    assert not escalate_ticket("CUST-2", a["ticket_id"])
    assert escalate_ticket("CUST-1", a["ticket_id"])