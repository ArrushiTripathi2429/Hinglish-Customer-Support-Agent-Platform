"""Dense search over policy chunks."""

from app.rag import store
from app.rag.embeddings import embed


def search(query: str, k: int = 4) -> list[dict]:
    if not query.strip():
        return []
    return store.query(embed([query])[0], k)