import pytest
from langchain_core.messages import AIMessage

from app.rag import rewrite
from tests.fakes import FakeLLM


def test_rewrite_uses_model_reply(monkeypatch):
    monkeypatch.setattr(rewrite, "get_router_llm", lambda: FakeLLM(AIMessage(content=" refund timeline ")))
    assert rewrite.rewrite_query("paisa kab aayega") == "refund timeline"


def test_rewrite_falls_back_unless_strict(monkeypatch):
    def broken():
        raise RuntimeError("rate limit")

    monkeypatch.setattr(rewrite, "get_router_llm", broken)
    assert rewrite.rewrite_query("paisa kab aayega") == "paisa kab aayega"
    with pytest.raises(RuntimeError):
        rewrite.rewrite_query("paisa kab aayega", strict=True)
