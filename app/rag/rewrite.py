"""Policy docs are in English, so Hinglish questions are rewritten before search."""

import logging

from langchain_core.messages import HumanMessage, SystemMessage

from app.llm.client import get_router_llm
from app.llm.loader import load_prompt

logger = logging.getLogger(__name__)


def rewrite_query(query: str, strict: bool = False) -> str:
    """Falls back to the original query on failure; strict=True raises (used by evals)."""
    try:
        reply = get_router_llm().invoke(
            [SystemMessage(content=load_prompt("query_rewrite_v1")), HumanMessage(content=query)]
        )
        text = str(reply.content).strip()
        if not text:
            raise ValueError("empty rewrite")
        return text[:300]
    except Exception:
        if strict:
            raise
        logger.warning("query rewrite failed, searching with the original", exc_info=True)
        return query
