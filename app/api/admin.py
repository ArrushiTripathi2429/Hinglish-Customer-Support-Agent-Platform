"""Human approval of paused refunds."""

import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from langgraph.types import Command
from pydantic import BaseModel, StrictBool

from app.api.chat import last_reply, thread_locks
from app.config import get_settings
from app.infra.langfuse import trace_config


def require_admin(x_admin_key: str = Header(default="")) -> None:
    expected = get_settings().admin_api_key
    # no key configured means nobody gets in
    if not expected or not secrets.compare_digest(x_admin_key.encode(), expected.encode()):
        raise HTTPException(401, "invalid admin key")


router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


class Decision(BaseModel):
    approved: StrictBool


@router.post("/refunds/{thread_id}/decision")
def decide(thread_id: str, body: Decision, request: Request) -> dict:
    graph = request.app.state.graph
    config = trace_config(thread_id)
    with thread_locks[thread_id]:  # stops two admins deciding at once
        if "approval_gate" not in graph.get_state(config).next:
            raise HTTPException(409, "no refund waiting for approval")
        result = graph.invoke(Command(resume={"approved": body.approved}), config)
    return {"refund_status": result["refund_request"]["status"], "reply": last_reply(result)}