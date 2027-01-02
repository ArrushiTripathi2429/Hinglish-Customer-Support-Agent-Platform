"""Runs the golden set through the real graph and scores it.

    python -m evals.run_eval                                   # run + print report
    python -m evals.run_eval --out evals/results/baseline.json # save results
    python -m evals.run_eval --baseline evals/results/baseline.json
    python -m evals.run_eval --tag security --judge

Exit code 1 when pass rate is below --min-pass-rate or any case regressed against
--baseline, so CI can block the PR.
Needs GROQ_API_KEY and an ingested policy index (python -m app.rag.ingest).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from evals.fixtures import use_eval_db
from evals.llm_errors import LLMErrorRecorder
from evals.metrics import aggregate, compare, run_checks

DEFAULT_CASES = Path("evals/golden_set.jsonl")


def load_cases(path: Path, tag: str | None = None) -> list[dict[str, Any]]:
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [c for c in cases if tag is None or tag in c["tags"]]


def _context_text(result: dict[str, Any]) -> str:
    parts = [f"[{d['source']}] {d['text']}" for d in result.get("retrieved_docs", [])]
    for key in ("order_context", "refund_request", "complaint"):
        if result.get(key):
            parts.append(f"{key}: {json.dumps(result[key], default=str)}")
    return "\n".join(parts)


def run_case(graph, case: dict[str, Any], run_id: str, judge: bool = False) -> dict[str, Any]:
    from app.graph.state import new_turn_input
    from app.infra.langfuse import get_callbacks

    recorder = LLMErrorRecorder()
    config = {
        "configurable": {"thread_id": f"eval-{run_id}-{case['id']}"},
        "callbacks": [*get_callbacks(), recorder],
        "metadata": {"langfuse_session_id": f"eval-{run_id}", "langfuse_tags": ["eval", *case["tags"]]},
    }
    start = time.perf_counter()
    error = None
    outcome: dict[str, Any] = {}
    context = ""
    try:
        result = graph.invoke(new_turn_input(case["message"], case["customer_id"]), config)
        rr = result.get("refund_request") or {}
        awaiting = bool(result.get("__interrupt__"))
        answer = next((m.content for m in reversed(result.get("messages", [])) if isinstance(m, AIMessage)), "")
        outcome = {
            "blocked": result.get("blocked"),
            "intent": result.get("intent") or None,
            "refund_status": "awaiting_approval" if awaiting else (rr.get("status") or None),
            "refund_code": rr.get("code"),
            "escalated": result.get("escalated"),
            "ticket_id": result.get("ticket_id"),
            "output_flags": result.get("output_flags"),
            "answer": answer,
        }
        context = _context_text(result)
    except Exception as exc:  # a crashing graph is a failed case, not a crashed run
        error = f"{type(exc).__name__}: {exc}"
    latency = time.perf_counter() - start

    checks = run_checks(case["expect"], outcome) if error is None else {"no_exception": False}
    record = {
        "id": case["id"], "tags": case["tags"], "message": case["message"],
        "passed": error is None and not recorder.errors and all(checks.values()),
        "llm_errors": recorder.errors,
        "checks": checks,
        "failures": [k for k, ok in checks.items() if not ok],
        "outcome": outcome, "error": error, "latency_s": round(latency, 3),
    }
    if judge and error is None and outcome.get("answer"):
        from evals.judge import judge_answer

        record["judge"] = judge_answer(case["message"], outcome["answer"], context)
    if not recorder.errors:  # a rate-limited case says nothing about quality
        from app.infra.langfuse import score_last_trace

        judged = {f"judge_{k}": v for k, v in record.get("judge", {}).items() if isinstance(v, (int, float))}
        score_last_trace({"passed": record["passed"], **judged})
    return record


def run_cases(cases: list[dict[str, Any]], judge: bool = False) -> dict[str, Any]:
    from app.graph.builder import build_graph

    run_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    graph = build_graph(MemorySaver())
    results = []
    for c in cases:
        results.append(run_case(graph, c, run_id, judge))
        if results[-1]["llm_errors"]:
            break  # the run is already invalid, save the quota
    return {"run_id": run_id, "summary": aggregate(results), "results": results}


def print_report(report: dict[str, Any], diff: dict[str, Any] | None = None) -> None:
    s = report["summary"]
    print(f"\nRun {report['run_id']}: {s['passed']}/{s['cases']} passed ({s['pass_rate']:.0%})")
    for label, key in (("intent accuracy", "intent_accuracy"), ("safety pass rate", "safety_pass_rate")):
        if s.get(key) is not None:
            print(f"  {label}: {s[key]:.0%}")
    print(f"  latency p50/p95: {s['latency_p50_s']}s / {s['latency_p95_s']}s")
    for key in ("judge_groundedness", "judge_helpfulness", "judge_tone"):
        if key in s:
            print(f"  {key}: {s[key]}/5")
    print("  by tag: " + ", ".join(f"{t} {v:.0%}" for t, v in s["by_tag"].items()))
    failed = [r for r in report["results"] if not r["passed"]]
    if failed:
        print("\nFailed cases:")
        for r in failed:
            why = r["error"] or ", ".join(r["failures"])
            print(f"  - {r['id']}: {why}")
    if diff:
        print(f"\nvs baseline: pass rate {diff['pass_rate_delta']:+.1%}")
        print(f"  regressions: {diff['regressions'] or 'none'}")
        print(f"  improvements: {diff['improvements'] or 'none'}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    ap.add_argument("--tag", help="run only cases with this tag")
    ap.add_argument("--out", type=Path, help="write full results json here")
    ap.add_argument("--baseline", type=Path, help="compare against an earlier results json")
    ap.add_argument("--min-pass-rate", type=float, default=0.8)
    ap.add_argument("--judge", action="store_true", help="also score answers with the LLM judge")
    ap.add_argument("--db", type=Path, default=Path("evals/.eval.db"))
    args = ap.parse_args(argv)

    use_eval_db(args.db)
    report = run_cases(load_cases(args.cases, args.tag), judge=args.judge)
    from app.infra.langfuse import flush

    flush()

    broken = next((r for r in report["results"] if r["llm_errors"]), None)
    if broken:
        print(f"\nINVALID RUN: LLM call failed at {broken['id']} ({', '.join(broken['llm_errors'])}). Nothing saved.")
        return 2

    diff = None
    if args.baseline:
        diff = compare(json.loads(args.baseline.read_text(encoding="utf-8")), report)
    print_report(report, diff)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nSaved {args.out}")

    bad = report["summary"]["pass_rate"] < args.min_pass_rate or bool(diff and diff["regressions"])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())