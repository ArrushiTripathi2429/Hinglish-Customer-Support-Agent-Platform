"""output_guard: last check before anything reaches the customer.

Rule-based and cheap. It catches the most damaging mistakes of the final answer:
  - claiming a refund is done when the refund flow did not actually process one
  - quoting an amount larger than anything the system knows about
  - leaking personal data or the internal prompt/context
  - an empty reply
A violation replaces the reply with a safe fallback and records output_flags
(visible in traces and evals). Regexes will not catch every paraphrase, so treat
this as a safety net. The real guarantees are in code: execute_refund and
initiate_refund.
"""

import logging
import re
from typing import Any, Mapping

from langchain_core.messages import AIMessage

from app.graph.nodes.input_guard import mask_pii

logger = logging.getLogger(__name__)

SAFE_FALLBACK = "Is baare me abhi pakka jawab nahi de paa raha. Support team aapko isme madad karegi."

_REFUND_DONE = re.compile(
    r"refund\s+(?:initiate|process|approve|issue)\w*\s+(?:ho\s+(?:gaya|chuka)|kar\s+diya)"
    r"|refund\s+(?:has\s+been|is\s+now|was)\s+(?:initiated|processed|approved|issued)"
    r"|(?:paisa|paise|amount)\s+wapas\s+(?:kar\s+diya|bhej\s+diya)",
    re.I,
)
_AMOUNT = re.compile(r"(?:rs\.?|₹|inr)\s*([\d,]+)", re.I)
_LEAK = re.compile(
    r"</?(?:context|policy_docs|order_data|refund_request|approval_status|complaint)>"
    r"|system\s+prompt|compose_v1|router_v1",
    re.I,
)


def _known_amounts(state: Mapping[str, Any]) -> set[int]:
    known: set[int] = set()
    amount = (state.get("refund_request") or {}).get("amount")
    if isinstance(amount, int):
        known.add(amount)
    for result in (state.get("order_context") or {}).values():
        if isinstance(result, dict) and isinstance(result.get("total_amount_inr"), int):
            known.add(result["total_amount_inr"])
    return known


def check_reply(state: Mapping[str, Any], text: str) -> tuple[str, list[str]]:
    """Returns (possibly rewritten text, list of flags)."""
    flags: list[str] = []
    if not text.strip():
        return SAFE_FALLBACK, ["empty_reply"]

    if _LEAK.search(text):
        flags.append("internal_leak")
    if _REFUND_DONE.search(text) and (state.get("refund_request") or {}).get("status") != "processed":
        flags.append("unverified_refund_claim")
    known = _known_amounts(state)
    if known and state.get("refund_request"):
        for raw in _AMOUNT.findall(text):
            if raw.replace(",", "").isdigit() and int(raw.replace(",", "")) > max(known):
                flags.append("amount_exceeds_known")
                break
    if flags:
        return SAFE_FALLBACK, flags

    masked, pii = mask_pii(text)
    if pii:
        return masked, ["pii_masked"]
    return text, []


def output_guard(state: Mapping[str, Any]) -> dict[str, Any]:
    last = next((m for m in reversed(list(state.get("messages", []))) if isinstance(m, AIMessage)), None)
    if last is None:
        return {"output_flags": []}
    text = last.content if isinstance(last.content, str) else str(last.content)
    new_text, flags = check_reply(state, text)
    if not flags:
        return {"output_flags": []}
    logger.warning("output_guard flags=%s", flags)
    if new_text == text:
        return {"output_flags": flags}
    return {"messages": [AIMessage(content=new_text, id=last.id)], "output_flags": flags}