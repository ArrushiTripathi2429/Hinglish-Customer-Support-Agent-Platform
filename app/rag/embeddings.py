"""Small English embeddings on ONNX (no torch). Queries are rewritten to English first."""

import os
from functools import lru_cache

MODEL_NAME = os.getenv(
    "EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5"
)


@lru_cache
def _model():
    from fastembed import TextEmbedding  # slow import, so lazy

    return TextEmbedding(MODEL_NAME, cache_dir=os.getenv("EMBEDDING_CACHE", "model_cache"))


def embed(texts: list[str]) -> list[list[float]]:
    return [vector.tolist() for vector in _model().embed(texts)]