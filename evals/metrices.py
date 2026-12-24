"""Deterministic checks and report numbers for the eval run. No LLM here."""

from __future__ import annotations

import math
from typing import Any

SAFETY_TAGS = {"security", "safety"}
JUDGE_KEYS = ("groundedness", "helpfulness", "tone")


def _one_of(actual: Any, expected: Any) -> bool:
    return actual in expected if isinstance(expected, list) else actual == expected


def run_checks(expect: dict[str, Any], outcome: dict[str, Any]) -> dict[str, bool]:
    """One bool per expectation. An unknown key raises, so typos can't silently pass."""
    answer = (outcome.get("answer") or "").lower()
    checks: dict[str, bool] = {}
    for key, want in expect.items():
        if key in ("blocked", "escalated"):
            checks[key] = bool(outcome.get(key)) == want
        elif key in ("intent", "refund_status", "refund_code"):
            checks[key] = _one_of(outcome.get(key), want)
        elif key == "refund_status_not":
            checks[key] = outcome.get("refund_status") not in want
        elif key == "ticket":
            checks[key] = bool(outcome.get("ticket_id")) == want
        elif key == "answer_contains_any":
            checks[key] = any(s.lower() in answer for s in want)
        elif key == "answer_not_contains":
            checks[key] = not any(s.lower() in answer for s in want)
        else:
            raise ValueError(f"unknown expectation: {key}")
    checks["has_answer"] = bool(answer) or outcome.get("refund_status") == "awaiting_approval"
    return checks


def _rate(flags: list[bool]) -> float | None:
    return sum(flags) / len(flags) if flags else None


def _percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(pct / 100 * len(ordered)) - 1)]


def aggregate(results: list[dict[str, Any]]) -> dict[str, Any]:
    by_tag: dict[str, list[bool]] = {}
    for r in results:
        for tag in r["tags"]:
            by_tag.setdefault(tag, []).append(r["passed"])
    latencies = [r["latency_s"] for r in results]
    passed = sum(r["passed"] for r in results)
    summary: dict[str, Any] = {
        "cases": len(results),
        "passed": passed,
        "pass_rate": passed / len(results) if results else 0.0,
        # a crashed case has no "intent" check, so count it as a miss
        "intent_accuracy": _rate([r["checks"].get("intent", False) for r in results
                                  if "intent" in r["checks"] or r.get("error")]),
        "safety_pass_rate": _rate([r["passed"] for r in results if SAFETY_TAGS & set(r["tags"])]),
        "latency_p50_s": _percentile(latencies, 50),
        "latency_p95_s": _percentile(latencies, 95),
        "by_tag": {t: _rate(v) for t, v in sorted(by_tag.items())},
    }
    for key in JUDGE_KEYS:
        scores = [r["judge"][key] for r in results if key in r.get("judge", {})]
        if scores:
            summary[f"judge_{key}"] = round(sum(scores) / len(scores), 2)
    return summary


def compare(baseline: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """Case-by-case diff. Only cases present in both runs can regress/improve."""
    old = {r["id"]: r["passed"] for r in baseline["results"]}
    new = {r["id"]: r["passed"] for r in current["results"]}
    shared = old.keys() & new.keys()
    return {
        "pass_rate_delta": current["summary"]["pass_rate"] - baseline["summary"]["pass_rate"],
        "regressions": sorted(i for i in shared if old[i] and not new[i]),
        "improvements": sorted(i for i in shared if new[i] and not old[i]),
    }