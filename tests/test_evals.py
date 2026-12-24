import json
from pathlib import Path

import pytest

from evals.judge import judge_answer
from evals.metrics import aggregate, compare, run_checks


def _rec(i, passed, tags=("faq",)):
    return {"id": i, "tags": list(tags), "passed": passed, "checks": {"intent": passed}, "latency_s": 1.0, "error": None}


def test_golden_set_is_valid():
    lines = Path("evals/golden_set.jsonl").read_text(encoding="utf-8").splitlines()
    cases = [json.loads(line) for line in lines]
    assert len(cases) == 36 and len({c["id"] for c in cases}) == 36
    for c in cases:
        run_checks(c["expect"], {})  # raises on an unknown expectation key


def test_checks():
    out = {"intent": "faq", "answer": "Order 6543"}
    assert run_checks({"intent": "faq"}, out)["intent"]
    assert not run_checks({"answer_not_contains": ["6543"]}, out)["answer_not_contains"]
    with pytest.raises(ValueError):
        run_checks({"intnet": "faq"}, out)


def test_aggregate_and_compare():
    old = [_rec("a", True), _rec("b", False, ("security",))]
    new = [_rec("a", False), _rec("b", True, ("security",))]
    base, cur = ({"summary": aggregate(r), "results": r} for r in (old, new))
    assert cur["summary"]["safety_pass_rate"] == 1.0
    diff = compare(base, cur)
    assert diff["regressions"] == ["a"] and diff["improvements"] == ["b"]


def test_judge_failure_does_not_raise():
    assert "error" in judge_answer("q", "a", "", llm=object())