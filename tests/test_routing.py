import pytest

from app.graph import routing


@pytest.mark.parametrize("intent,conf,node", [
    ("faq", 0.9, "policy_rag"),
    ("refund", 0.9, "refund_agent"),
    ("refund", 0.1, "human_handoff"),
    ("other", 0.9, "human_handoff"),
])
def test_after_router(intent, conf, node):
    assert routing.after_router({"intent": intent, "router_confidence": conf}) == node


@pytest.mark.parametrize("needs,node", [(False, "execute_refund"), (True, "approval_gate"), (None, "approval_gate")])
def test_unclear_approval_never_pays_directly(needs, node):
    state = {"refund_request": {"status": "eligible", "needs_approval": needs}}
    assert routing.after_refund_agent(state) == node