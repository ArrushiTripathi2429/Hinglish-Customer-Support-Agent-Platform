"""Multilingual embeddings. The model is downloaded on first use."""

import os
from functools import lru_cache

MODEL_NAME = os.getenv(
    "EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
)


@lru_cache
def _model():
    from sentence_transformers import SentenceTransformer  # slow import, so lazy

    return SentenceTransformer(MODEL_NAME)


def embed(texts: list[str]) -> list[list[float]]:
    return _model().encode(texts, normalize_embeddings=True).tolist()