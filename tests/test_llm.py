import pytest

from app.llm.loader import load_prompt


@pytest.mark.parametrize("name", [
    "router_v1", "order_agent_v1", "refund_intake_v1", "complaint_intake_v1", "compose_v1",
])
def test_prompts_load(name):
    assert load_prompt(name)


def test_missing_model_name_fails_clearly():
    from app.llm.client import _llm

    with pytest.raises(RuntimeError):
        _llm("", 0.0)