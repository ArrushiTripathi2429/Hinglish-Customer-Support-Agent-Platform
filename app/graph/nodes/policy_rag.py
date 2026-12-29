"""policy_rag: retrieves relevant policy chunks. The answer is written later by
compose_response, so this node only fills state['retrieved_docs']."""

import logging
from typing import Any, Mapping

from app.config import get_settings
from app.graph.state import last_human_text
from app.rag.retriever import search
from app.rag.rewrite import rewrite_query

logger = logging.getLogger(__name__)


def policy_rag(state: Mapping[str, Any]) -> dict[str, Any]:
    query = last_human_text(state)
    try:
        docs = search(rewrite_query(query), k=get_settings().retrieval_top_k)
    except Exception:
        logger.exception("policy retrieval failed")
        docs = []
    return {"retrieved_docs": docs}