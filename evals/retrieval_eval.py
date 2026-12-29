"""Scores the retriever alone: did the right policy chunk come back? No LLM calls.

Run: python -m app.rag.ingest && python -m evals.retrieval_eval
"""

import json
import sys
from pathlib import Path

from app.rag.retriever import search
from app.rag.rewrite import rewrite_query

CASES = Path(__file__).with_name("retrieval_set.jsonl")


def first_hit_rank(docs: list[dict], relevant: list[str]) -> int | None:
    """1-based position of the first correct chunk, None if it never showed up."""
    for rank, doc in enumerate(docs, 1):
        if f"{doc['source']}#{doc['heading']}" in relevant:
            return rank
    return None


def score(ranks: list[int | None], k: int) -> dict[str, float]:
    n = len(ranks)
    return {
        "hit@1": sum(r == 1 for r in ranks) / n,
        f"hit@{k}": sum(r is not None and r <= k for r in ranks) / n,
        "mrr": sum(1 / r for r in ranks if r) / n,
    }


def main(k: int = 3, rewrite: bool = False) -> None:
    lines = CASES.read_text(encoding="utf-8").splitlines()
    cases = [json.loads(line) for line in lines if line.strip()]
    ranks = []
    for case in cases:
        query = rewrite_query(case["query"], strict=True) if rewrite else case["query"]
        docs = search(query, k)
        ranks.append(first_hit_rank(docs, case["relevant"]))
        if ranks[-1] != 1:
            got = f"{docs[0]['source']}#{docs[0]['heading']}" if docs else "nothing"
            print(f"  {case['id']} rank={ranks[-1]} top={got} | {case['query']}")
    print(f"\n{len(cases)} queries: " + ", ".join(f"{m} {v:.2f}" for m, v in score(ranks, k).items()))


if __name__ == "__main__":
    main(rewrite="--rewrite" in sys.argv)
