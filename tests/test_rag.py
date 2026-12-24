import pytest
from qdrant_client import QdrantClient

from app.rag import ingest, retriever, store

WORDS = ["refund", "shipping", "return", "damaged"]


def fake_embed(texts):
    return [[t.lower().count(w) + 0.01 for w in WORDS] for t in texts]


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    client = QdrantClient(":memory:")
    monkeypatch.setattr(store, "get_client", lambda: client)
    monkeypatch.setattr(ingest, "embed", fake_embed)
    monkeypatch.setattr(retriever, "embed", fake_embed)


def test_chunks_follow_headings():
    chunks = ingest.chunk_markdown("# T\n## A\none\n## B\ntwo", "x.md")
    assert [c["heading"] for c in chunks] == ["A", "B"]
    assert chunks[0]["text"] == "T - A\none"


def test_ingest_and_search():
    assert ingest.ingest() > 0
    assert ingest.ingest() > 0  # re-running must not fail
    hits = retriever.search("shipping", k=2)
    assert len(hits) == 2 and hits[0]["source"] == "shipping_policy.md"


def test_blank_query():
    assert retriever.search("  ") == []