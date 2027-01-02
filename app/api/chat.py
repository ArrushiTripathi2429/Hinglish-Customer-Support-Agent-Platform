"""Chat endpoints. customer_id in the request body is TEMPORARY until real auth."""

import threading
import uuid
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel, Field

from app.api.rate_limit import chat_limit
from app.graph.state import new_turn_input
from app.infra.langfuse import trace_config

router = APIRouter()
thread_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)

PENDING_REPLY = "Aapki refund request team review ke liye bhej di gayi hai. Update yahin milega."


class ChatRequest(BaseModel):
    customer_id: str = Field(min_length=1, max_length=64)
    message: str = Field(max_length=4000)
    thread_id: str | None = Field(default=None, max_length=64)


class ChatResponse(BaseModel):
    thread_id: str
    reply: str
    status: str  # ok | awaiting_approval


def last_reply(values: dict) -> str:
    return next((str(m.content) for m in reversed(values.get("messages", [])) if isinstance(m, AIMessage)), "")


def _owned_state(graph, thread_id: str, customer_id: str):
    state = graph.get_state({"configurable": {"thread_id": thread_id}})
    owner = state.values.get("customer_id")
    if owner and owner != customer_id:
        raise HTTPException(404, "thread not found")
    return state


@router.post("/chat", response_model=ChatResponse, dependencies=[Depends(chat_limit)])
def chat(body: ChatRequest, request: Request) -> ChatResponse:
    graph = request.app.state.graph
    thread_id = body.thread_id or uuid.uuid4().hex
    with thread_locks[thread_id]:
        # a new run would discard the paused approval, so don't start one
        if "approval_gate" in _owned_state(graph, thread_id, body.customer_id).next:
            return ChatResponse(thread_id=thread_id, reply=PENDING_REPLY, status="awaiting_approval")
        result = graph.invoke(new_turn_input(body.message, body.customer_id), trace_config(thread_id))
    if result.get("__interrupt__"):
        return ChatResponse(thread_id=thread_id, reply=PENDING_REPLY, status="awaiting_approval")
    return ChatResponse(thread_id=thread_id, reply=last_reply(result), status="ok")


@router.get("/chat/{thread_id}/messages")
def messages(thread_id: str, customer_id: str, request: Request) -> list[dict]:
    state = _owned_state(request.app.state.graph, thread_id, customer_id)
    if not state.values:
        raise HTTPException(404, "thread not found")
    return [
        {"role": "customer" if isinstance(m, HumanMessage) else "agent", "text": str(m.content)}
        for m in state.values.get("messages", [])
    ]