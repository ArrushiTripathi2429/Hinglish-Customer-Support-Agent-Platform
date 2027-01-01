"""Router agent: classify intent + language with a small model.

Reads the last human message (already sanitized + PII-masked by input_guard).
If input_guard flagged the message as suspect, we downgrade confidence so the
graph prefers a clarifying question over a wrong tool call.
"""
from __future__ import annotations

import logging
from typing import Any, Mapping

from langchain_core.messages import BaseMessage, HumanMessage
from pydantic import BaseModel, Field, field_validator

from app.config import ROUTER_MODEL, ROUTER_CONFIDENCE_FLOOR
from app.llm.client import get_structured, load_prompt

logger = logging.getLogger(__name__)

PROMPT = load_prompt("router_v1")

# how many past turns to show the router (context helps disambiguate follow-ups)
CONTEXT_TURNS = 4


class RouterOutput(BaseModel):
    intent: str = Field(..., pattern="^(faq|order_status|refund|complaint|greeting|other)$")
    language: str = Field(..., pattern="^(hinglish|en|hi)$")
    confidence: float = Field(..., ge=0.0, le=1.0)

    @field_validator("confidence")
    @classmethod
    def _round(cls, v: float) -> float:
        return round(v, 2)


def _recent_context(messages: list[BaseMessage]) -> str:
    """Last N turns as 'role: text' lines, excluding the current (last) human msg."""
    if len(messages) <= 1:
        return "(no prior context)"
    tail = messages[-CONTEXT_TURNS - 1 : -1]
    lines: list[str] = []
    for m in tail:
        role = "customer" if isinstance(m, HumanMessage) else "agent"
        content = m.content if isinstance(m.content, str) else str(m.content)
        lines.append(f"{role}: {content}")
    return "\n".join(lines) or "(no prior context)"


def _last_human(messages: list[BaseMessage]) -> HumanMessage | None:
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            return m
    return None


def _fallback(intent: str = "other", language: str = "hinglish", conf: float = 0.0) -> dict[str, Any]:
    return {
        "intent": intent,
        "language": language,
        "router_confidence": conf,
        "trace_tags": {"router_fallback": "true"},
    }


def router(state: Mapping[str, Any]) -> dict[str, Any]:
    msgs = list(state.get("messages", []))
    last = _last_human(msgs)
    if last is None:
        return _fallback(conf=0.0)

    text = last.content if isinstance(last.content, str) else str(last.content)
    context = _recent_context(msgs)

    user_prompt = (
        f"Recent context:\n{context}\n\n"
        f"Current customer message:\n{text}"
    )

    try:
        out: RouterOutput = get_structured(
            model=ROUTER_MODEL,
            schema=RouterOutput,
            system=PROMPT,
            user=user_prompt,
            temperature=0.0,
        )
    except Exception as exc:  # noqa: BLE001 - we want the graph to survive
        logger.warning("router failed: %s", exc.__class__.__name__)
        return _fallback(conf=0.0)

    conf = out.confidence

    # Input guard signalled a suspicious message — don't trust a high-confidence
    # routing decision on it. Force a low-confidence path -> clarification/handoff.
    if state.get("injection_suspected"):
        conf = min(conf, ROUTER_CONFIDENCE_FLOOR - 0.01)

    if conf < ROUTER_CONFIDENCE_FLOOR:
        logger.info(
            "router low_confidence intent=%s conf=%.2f", out.intent, conf
        )

    return {
        "intent": out.intent,
        "language": out.language,
        "router_confidence": conf,
        "trace_tags": {
            "router_intent": out.intent,
            "router_language": out.language,
            "router_confidence": f"{conf:.2f}",
        },
    }