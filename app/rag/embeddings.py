"""Multilingual embeddings on ONNX (no torch). The model is downloaded on first use."""

import os
from functools import lru_cache

MODEL_NAME = os.getenv(
    "EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
)


@lru_cache
def _model():
    from fastembed import TextEmbedding  # slow import, so lazy

    return TextEmbedding(MODEL_NAME, cache_dir=os.getenv("EMBEDDING_CACHE", "model_cache"))


def embed(texts: list[str]) -> list[list[float]]:
    return [vector.tolist() for vector in _model().embed(texts)]