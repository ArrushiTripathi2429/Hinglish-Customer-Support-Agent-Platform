"""Local on-disk Qdrant. Only one process can open the folder at a time."""

import atexit
import os
from functools import lru_cache

from qdrant_client import QdrantClient, models

COLLECTION = "policies"


@lru_cache
def get_client() -> QdrantClient:
    client = QdrantClient(path=os.getenv("QDRANT_PATH", "qdrant_data"))
    atexit.register(client.close)  # close before Python starts tearing modules down
    return client


def recreate(chunks: list[dict], vectors: list[list[float]]) -> None:
    client = get_client()
    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    client.create_collection(
        COLLECTION,
        vectors_config=models.VectorParams(size=len(vectors[0]), distance=models.Distance.COSINE),
    )
    client.upsert(COLLECTION, points=[
        models.PointStruct(id=i, vector=v, payload=c)
        for i, (c, v) in enumerate(zip(chunks, vectors))
    ])


def query(vector: list[float], k: int) -> list[dict]:
    hits = get_client().query_points(COLLECTION, query=vector, limit=k).points
    return [{**h.payload, "score": round(h.score, 4)} for h in hits]