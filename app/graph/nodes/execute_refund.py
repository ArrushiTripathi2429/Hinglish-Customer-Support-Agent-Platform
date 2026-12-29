"""The only node that pays. initiate_refund re-checks the rules itself."""

import logging
from typing import Any, Mapping

from app.tools.refunds import initiate_refund

logger = logging.getLogger(__name__)


def execute_refund(state: Mapping[str, Any]) -> dict[str, Any]:
    request = state.get("refund_request") or {}
    if request.get("needs_approval") is not False and state.get("approval_status") != "approved":
        return {"refund_request": {**request, "status": "error", "code": "not_approved"}, "escalated": True}
    try:
        result = initiate_refund(
            state["customer_id"], request["order_id"], request["reason"], request["amount"]
        )
    except Exception:
        logger.exception("refund execution failed")
        result = {"status": "error", "code": "execution_failed"}
    update = {"refund_request": {**request, **result}}
    if result["status"] != "processed":
        update["escalated"] = True
    return update
