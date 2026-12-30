from langchain_core.language_models import BaseChatModel

from evals import run_eval


class RateLimitError(Exception):
    pass


class Limited(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "limited"

    def _generate(self, *args, **kwargs):
        raise RateLimitError("429")


class SwallowingGraph:
    """Behaves like our nodes: the LLM fails, the graph still returns."""

    def invoke(self, state, config):
        try:
            Limited().invoke("hi", config)
        except RateLimitError:
            pass
        return {}


CASE = {"id": "x", "tags": [], "customer_id": "CUST-1", "message": "hi", "expect": {}}


def test_swallowed_llm_error_is_recorded():
    record = run_eval.run_case(SwallowingGraph(), CASE, "test")
    assert record["llm_errors"] == ["RateLimitError"]
    assert record["passed"] is False


def test_invalid_run_is_not_saved(tmp_path, monkeypatch):
    monkeypatch.setattr("app.graph.builder.build_graph", lambda *a, **k: SwallowingGraph())
    monkeypatch.setattr(run_eval, "use_eval_db", lambda path: None)
    out = tmp_path / "baseline.json"
    assert run_eval.main(["--out", str(out)]) == 2
    assert not out.exists()
