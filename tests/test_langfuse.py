from langchain_core.messages import HumanMessage

from app.infra import langfuse


def test_mask_nested_pii():
    out = str(langfuse.mask(data={"m": [HumanMessage(content="mail me at a.b@example.com")]}))
    assert "a.b@example.com" not in out


def test_tracing_off_without_keys(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    langfuse._handler.cache_clear()
    config = langfuse.trace_config("t1")
    assert config["callbacks"] == [] and config["configurable"]["thread_id"] == "t1"
    langfuse.flush()  # must not raise