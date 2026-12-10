"""
The user-facing API process: Layer 5 chat console + Layer 6 notification-token
registration. Kept separate from the ingestion app (app/main.py) on purpose, so
a burst of slow LLM chat requests can never starve telemetry ingestion.

Run:  uvicorn app.api_main:app --host 0.0.0.0 --port 8001
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db import close_pool, init_pool
from app.layer5.chat_service import router as chat_router
from app.layer6.token_routes import router as token_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.db_pool = await init_pool()
    try:
        yield
    finally:
        await close_pool()


app = FastAPI(title="NPMAI - User API (chat + notification tokens)", lifespan=lifespan)
app.include_router(chat_router)
app.include_router(token_router)


@app.get("/health")
async def health():
    return {"status": "ok"}
