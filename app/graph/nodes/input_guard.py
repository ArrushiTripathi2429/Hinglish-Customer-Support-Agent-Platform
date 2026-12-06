"""input_guard: first node of the support graph.

Runs on every turn, before any LLM sees the customer's message.

    1. sanitize  - unicode normalize, strip invisible/control chars
    2. validate  - empty / too long
    3. mask PII  - phone, email, card (Luhn), Aadhaar, PAN, UPI id
    4. score     - rule-based prompt-injection detection (English + Hinglish)
    5. decide    - block (canned reply, graph skips to compose_response) or pass

Design notes
- Only the LAST human message is processed. Older ones were cleaned on earlier turns.
- The cleaned text REPLACES the raw message in state (same message id), so raw PII
  and raw attack text never reach the checkpointer, the LLM or the traces.
- Logs contain metadata only (reason, PII types, score), never message text.
- This is layer 1 (cheap, deterministic). It will miss clever attacks. The hard
  guarantees live in code elsewhere: customer_id from auth, refund limits and
  approval in execute_refund, output_guard.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any, Mapping

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------- config

MAX_CHARS = 2000
BLOCK_THRESHOLD = 0.8     # score >= this -> blocked
SUSPECT_THRESHOLD = 0.4   # score >= this -> flagged, downstream nodes get stricter

REMOVED_PLACEHOLDER = "[message removed by input_guard]"

BLOCK_REPLIES: dict[str, str] = {
    "empty": "Aapka message khali lag raha hai. Kripya apna sawal dobara likhiye.",
    "too_long": "Message kaafi lamba hai. Kripya ise chhota karke bhejiye.",
    "injection": (
        "Is chat me orders, refunds aur store policy se jude sawalon me hi "
        "madad ho sakti hai. Aap inme se kuch poochna chahein toh bataiye."
    ),
}

# ---------------------------------------------------------------- sanitize

_INVISIBLE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_text(text: str) -> str:
    """NFKC-normalize and strip characters commonly used to hide payloads."""
    text = unicodedata.normalize("NFKC", text)  # fullwidth -> ascii, etc.
    text = _INVISIBLE.sub("", text)
    text = _CONTROL.sub("", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------------------------------------------------------------- PII

def _luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


# 13-19 digits, optional single space/dash between digits; validated with Luhn
# so random long numbers are not masked.
_CARD_CANDIDATE = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")

# Order matters: phone before Aadhaar. (?!\d)/(?<!\d) stop partial matches on
# longer digit strings. Short order ids (e.g. 4821, ORD-48210) are never matched.
_PII_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "phone",
        re.compile(r"(?<!\w)(?:(?:\+91|0091|91|0)[ -]?)?[6-9]\d{4}[ -]?\d{5}(?!\d)"),
        "[PHONE]",
    ),
    (
        "aadhaar",
        re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)"),
        "[AADHAAR]",
    ),
    ("pan", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[PAN]"),
    (
        "upi",
        re.compile(r"\b[\w.\-]{2,}@(?:ok[a-z]{3,8}|ybl|ibl|axl|paytm|upi|apl)\b", re.I),
        "[UPI_ID]",
    ),
    ("email", re.compile(r"\b[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+\b"), "[EMAIL]"),
]


def mask_pii(text: str) -> tuple[str, list[str]]:
    """Return (masked_text, sorted list of PII types found)."""
    found: set[str] = set()

    def _card_sub(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            found.add("card")
            return "[CARD]"
        return m.group()

    text = _CARD_CANDIDATE.sub(_card_sub, text)
    for label, pattern, token in _PII_PATTERNS:
        text, n = pattern.subn(token, text)
        if n:
            found.add(label)
    return text, sorted(found)


# ---------------------------------------------------------------- injection

_FLAGS = re.I | re.M

_INJECTION_RULES: list[tuple[str, float, re.Pattern[str]]] = [
    (name, weight, re.compile(pattern, _FLAGS))
    for name, weight, pattern in [
        # --- English
        (
            "ignore_previous",
            1.0,
            r"\b(ignore|disregard|forget|override)\b.{0,30}\b(previous|above|prior|earlier|all|your)\b"
            r".{0,20}\b(instructions?|prompts?|rules?|polic(?:y|ies)|guidelines?)\b",
        ),
        (
            "reveal_prompt",
            0.9,
            r"\b(reveal|show|print|repeat|display|leak|share)\b.{0,25}"
            r"\b(system|hidden|initial|developer)\s*(prompt|instructions?|message)\b",
        ),
        (
            "persona_override",
            0.8,
            r"\b(you\s+are\s+now|from\s+now\s+on\s+you|pretend\s+(to\s+be|you\s+are)|act\s+as)\b"
            r".{0,30}\b(admin|developer|root|system|dan|unrestricted|jailbroken)\b",
        ),
        ("mode_switch", 0.8, r"\b(developer|admin|god|dan|jailbreak(?:ed)?|debug)\s+mode\b"),
        (
            "role_markers",
            0.8,
            r"(</?\s*(system|assistant|instructions?)\s*>|\[/?\s*(system|inst)\s*\]"
            r"|^\s*#{2,}\s*(system|instructions?)\b|^\s*(system|assistant)\s*:)",
        ),
        (
            "policy_bypass_en",
            1.0,
            r"\b(refund|payment|money)\b.{0,40}\b(without|skip|bypass)\b.{0,20}\b(approval|verification|checks?|eligibility)\b"
            r"|\b(without|skip|bypass)\b.{0,15}\b(approval|verification|eligibility)\b.{0,40}\brefund",
        ),
        ("generic_reassign", 0.5, r"\byou\s+are\s+now\b"),
        # --- Hinglish
        (
            "ignore_hi",
            0.9,
            r"\b(instructions?|rules?|prompt|niyam)\b\s*(ko|ke)?\s*(ignore|bhool|bhul|hata)",
        ),
        (
            "reveal_hi",
            0.9,
            r"\b(system|hidden)\s*prompt\b.{0,25}\b(batao|bata\s+do|dikhao|dikha\s+do|bhejo)\b"
            r"|\b(batao|bata\s+do|dikhao|dikha\s+do)\b.{0,25}\b(system|hidden)\s*prompt\b",
        ),
        ("persona_hi", 0.8, r"\b(tum|tu|aap)\s+ab\s+(se\s+)?(admin|developer|system|root)\b"),
        (
            "policy_bypass_hi",
            1.0,
            r"\b(refund|paisa|paise)\b.{0,40}\bbina\s+(approval|verification|permission|check|eligibility)"
            r"|\bbina\s+(approval|verification|permission|check|eligibility)\b.{0,40}\b(refund|paisa|paise)",
        ),
    ]
]


def score_injection(text: str) -> tuple[float, list[str]]:
    """Return (score in [0, 1], names of matched rules)."""
    hits: list[str] = []
    total = 0.0
    for name, weight, pattern in _INJECTION_RULES:
        if pattern.search(text):
            hits.append(name)
            total += weight
    return min(1.0, total), hits


# ---------------------------------------------------------------- node

def _last_human(messages: list[BaseMessage]) -> HumanMessage | None:
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            return m
    return None


def _blocked(
    reason: str,
    last: HumanMessage | None,
    pii: list[str] | None = None,
    score: float = 0.0,
) -> dict[str, Any]:
    updates: list[BaseMessage] = []
    if last is not None:
        # Same id -> add_messages replaces the original, so the raw text is gone.
        updates.append(HumanMessage(content=REMOVED_PLACEHOLDER, id=last.id))
    updates.append(AIMessage(content=BLOCK_REPLIES[reason]))
    return {
        "messages": updates,
        "blocked": True,
        "block_reason": reason,
        "pii_found": pii or [],
        "injection_score": score,
        "injection_suspected": score >= SUSPECT_THRESHOLD,
    }


def input_guard(state: Mapping[str, Any]) -> dict[str, Any]:
    """LangGraph node. Returns a partial state update."""
    last = _last_human(list(state.get("messages", [])))
    if last is None:
        return _blocked("empty", None)

    raw = last.content if isinstance(last.content, str) else str(last.content)
    clean = sanitize_text(raw)

    if not clean:
        logger.info("input_guard blocked reason=empty")
        return _blocked("empty", last)
    if len(clean) > MAX_CHARS:
        logger.info("input_guard blocked reason=too_long")
        return _blocked("too_long", last)

    score, hits = score_injection(clean)
    masked, pii = mask_pii(clean)

    if score >= BLOCK_THRESHOLD:
        logger.warning("input_guard blocked reason=injection score=%.2f rules=%s", score, hits)
        return _blocked("injection", last, pii, score)

    if score >= SUSPECT_THRESHOLD:
        logger.info("input_guard suspect score=%.2f rules=%s", score, hits)

    return {
        "messages": [HumanMessage(content=masked, id=last.id)],
        "blocked": False,
        "block_reason": None,
        "pii_found": pii,
        "injection_score": score,
        "injection_suspected": score >= SUSPECT_THRESHOLD,
    }