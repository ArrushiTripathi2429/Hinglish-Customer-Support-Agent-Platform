"""FastAPI entry point. Run: uvicorn app.main:app --reload"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from langgraph.checkpoint.memory import MemorySaver

from app.api import admin, chat
from app.db.session import init_db
from app.graph.builder import build_graph
from app.infra.langfuse import flush


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    app.state.graph = build_graph(MemorySaver())  # pending approvals are lost on restart
    yield
    flush()


app = FastAPI(title="Hinglish Support Agent", lifespan=lifespan)
app.include_router(chat.router)
app.include_router(admin.router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}