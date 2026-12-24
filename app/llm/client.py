"""The only place that talks to Groq. Model routing can be swapped here later."""

from functools import lru_cache
from typing import TypeVar

from langchain_groq import ChatGroq
from pydantic import BaseModel

from app.config import ANSWER_MODEL, ROUTER_MODEL
from app.llm.loader import load_prompt  # router.py imports it from here

T = TypeVar("T", bound=BaseModel)


@lru_cache
def _llm(model: str, temperature: float) -> ChatGroq:
    if not model:
        raise RuntimeError("Set ROUTER_MODEL and ANSWER_MODEL in .env")
    return ChatGroq(model=model, temperature=temperature, timeout=20, max_retries=2)


def get_router_llm() -> ChatGroq:
    """Small/fast model: classification and extraction."""
    return _llm(ROUTER_MODEL, 0.0)


def get_answer_llm() -> ChatGroq:
    """Stronger model: tool calls and customer replies."""
    return _llm(ANSWER_MODEL, 0.2)


def get_structured(model: str, schema: type[T], system: str, user: str, temperature: float = 0.0) -> T:
    llm = _llm(model, temperature).with_structured_output(schema)
    result = llm.invoke([("system", system), ("human", user)])
    if result is None:
        raise ValueError("no structured output")
    return result