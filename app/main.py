"""FastAPI entry point. Run: uvicorn app.main:app --reload"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db.session import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()  # creates missing tables on startup
    yield


app = FastAPI(title="Hinglish Support Agent", lifespan=lifespan)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}