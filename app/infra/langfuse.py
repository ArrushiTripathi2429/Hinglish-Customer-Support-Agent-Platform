"""Optional LangFuse tracing. Without keys in .env the app runs with tracing off."""

import logging
import os
from functools import lru_cache
from typing import Any

from pydantic import BaseModel

from app.graph.nodes.input_guard import mask_pii

logger = logging.getLogger(__name__)


def mask(data: Any = None, **_: Any) -> Any:
    """Removes PII from everything before it leaves the process."""
    if isinstance(data, str):
        return mask_pii(data)[0]
    if isinstance(data, dict):
        return {k: mask(data=v) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [mask(data=v) for v in data]
    if isinstance(data, BaseModel):  # LangChain messages
        return mask(data=data.model_dump())
    return data


@lru_cache
def _handler():
    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        return None
    try:
        from langfuse import Langfuse
        from langfuse.langchain import CallbackHandler

        Langfuse(mask=mask)  # must be created before the handler
        return CallbackHandler()
    except Exception:
        logger.exception("LangFuse setup failed, tracing is off")
        return None


def trace_config(thread_id: str) -> dict:
    """Pass as config to graph.invoke(); groups a chat's turns into one session."""
    handler = _handler()
    return {
        "configurable": {"thread_id": thread_id},
        "callbacks": [handler] if handler else [],
        "metadata": {"langfuse_session_id": thread_id},
    }


def flush() -> None:
    """Call on app shutdown so buffered traces are sent."""
    if _handler():
        from langfuse import get_client

        get_client().flush()

def get_callbacks() -> list:
    """Used by evals/run_eval.py."""
    handler = _handler()
    return [handler] if handler else []


def score_last_trace(scores: dict[str, float]) -> None:
    """Attaches eval scores to the trace of the graph run that just finished."""
    handler = _handler()
    if not handler or not handler.last_trace_id:
        return
    from langfuse import get_client

    for name, value in scores.items():
        get_client().create_score(
            trace_id=handler.last_trace_id, name=name, value=float(value), data_type="NUMERIC")
