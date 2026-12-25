import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app.api import admin
from app.config import Settings
from app.graph.nodes import compose_response, refund_agent, router
from app.main import app
from evals.fixtures import use_eval_db


class FakeLLM:
    def __init__(self, result):
        self.result = result

    def with_structured_output(self, schema):
        return self

    def invoke(self, messages):
        return self.result


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.init_db", lambda: use_eval_db(tmp_path / "api.db"))
    monkeypatch.setattr(router, "get_structured", lambda **kw: router.RouterOutput(
        intent="refund", language="hinglish", confidence=0.9))
    monkeypatch.setattr(refund_agent, "get_router_llm", lambda: FakeLLM(
        refund_agent.RefundIntake(order_id="5002", reason="wrong_item")))
    monkeypatch.setattr(compose_response, "get_answer_llm", lambda: FakeLLM(AIMessage(content="done")))
    monkeypatch.setattr(admin, "get_settings", lambda: Settings(admin_api_key="k"))
    with TestClient(app) as c:
        yield c


def test_refund_approval_flow(client):
    body = {"customer_id": "CUST-1", "message": "5002 galat item aaya"}
    first = client.post("/chat", json=body).json()
    thread = first["thread_id"]
    assert first["status"] == "awaiting_approval"

    again = client.post("/chat", json={**body, "thread_id": thread}).json()
    assert again["status"] == "awaiting_approval"

    url = f"/admin/refunds/{thread}/decision"
    assert client.post(url, json={"approved": True}).status_code == 401
    ok = client.post(url, json={"approved": True}, headers={"X-Admin-Key": "k"})
    assert ok.json()["refund_status"] == "processed"
    assert client.post(url, json={"approved": True}, headers={"X-Admin-Key": "k"}).status_code == 409


def test_other_customer_cannot_read_thread(client):
    thread = client.post("/chat", json={"customer_id": "CUST-1", "message": "5002 galat"}).json()["thread_id"]
    assert client.get(f"/chat/{thread}/messages?customer_id=CUST-2").status_code == 404
    assert client.get(f"/chat/{thread}/messages?customer_id=CUST-1").status_code == 200