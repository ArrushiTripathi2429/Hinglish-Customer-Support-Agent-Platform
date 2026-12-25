from app.graph.nodes.complaint_agent import ComplaintAnalysis, _final_severity
from app.graph.nodes.output_guard import SAFE_FALLBACK, check_reply


def test_angry_customer_is_never_low():
    analysis = ComplaintAnalysis(category="service", severity="low", sentiment="angry", summary="x")
    assert _final_severity(analysis) == "medium"


def test_unverified_refund_claim_is_replaced():
    text, flags = check_reply({}, "Aapka refund has been processed.")
    assert text == SAFE_FALLBACK and flags == ["unverified_refund_claim"]


def test_processed_refund_claim_is_allowed():
    state = {"refund_request": {"status": "processed", "amount": 499}}
    assert check_reply(state, "Aapka refund has been processed.")[1] == []