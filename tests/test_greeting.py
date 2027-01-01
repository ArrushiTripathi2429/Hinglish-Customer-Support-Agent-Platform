from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from app.db.models import Ticket
from app.db.session import get_session
from app.graph.builder import build_graph
from app.graph.nodes import compose_response, router
from app.graph.state import new_turn_input
from tests.fakes import FakeLLM


def test_greeting_replies_without_ticket(db, monkeypatch):
    monkeypatch.setattr(compose_response, "get_answer_llm", lambda: FakeLLM(AIMessage(content="Namaste")))
    monkeypatch.setattr(router, "get_structured", lambda **kw: router.RouterOutput(
        intent="greeting", language="hinglish", confidence=0.95))
    graph = build_graph(MemorySaver())

    out = graph.invoke(new_turn_input("hii", "CUST-1"), {"configurable": {"thread_id": "g1"}})

    assert out["messages"][-1].content == "Namaste"
    assert not out["escalated"] and out["ticket_id"] is None
    with get_session() as s:
        assert s.query(Ticket).count() == 0
