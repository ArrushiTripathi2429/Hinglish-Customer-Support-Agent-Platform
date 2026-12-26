from app.graph.nodes.execute_refund import execute_refund


def _state(**over):
    request = {"order_id": "ORD-5002", "reason": "wrong_item", "amount": 2499, "needs_approval": True}
    return {"customer_id": "CUST-1", "refund_request": {**request, **over.pop("request", {})}, **over}


def test_no_payment_without_approval(db):
    out = execute_refund(_state())
    assert out["refund_request"]["code"] == "not_approved" and out["escalated"]


def test_approved_refund_is_processed(db):
    assert execute_refund(_state(approval_status="approved"))["refund_request"]["status"] == "processed"


def test_tampered_amount_is_rejected(db):
    out = execute_refund(_state(approval_status="approved", request={"amount": 9999}))
    assert out["refund_request"]["status"] == "rejected" and out["escalated"]