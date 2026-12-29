import json

from app.rag.ingest import POLICY_DIR, chunk_markdown
from evals.retrieval_eval import CASES, first_hit_rank, score


def test_labels_point_to_real_chunks():
    chunks = {
        f"{c['source']}#{c['heading']}"
        for f in POLICY_DIR.glob("*.md")
        for c in chunk_markdown(f.read_text(encoding="utf-8"), f.name)
    }
    for line in CASES.read_text(encoding="utf-8").splitlines():
        assert set(json.loads(line)["relevant"]) <= chunks


def test_metrics():
    docs = [{"source": "a", "heading": "x"}, {"source": "b", "heading": "y"}]
    assert first_hit_rank(docs, ["b#y"]) == 2 and first_hit_rank(docs, ["c#z"]) is None
    assert score([1, 2, None, 1], 3) == {"hit@1": 0.5, "hit@3": 0.75, "mrr": 0.625}
