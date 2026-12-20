# app/main.py — FastAPI app. On a long-running host, lifespan starts the queue worker loop.
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import tasks, webhook


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # TODO(M1): open asyncpg pool; if settings.run_worker_loop, start queue.worker.run_forever() task.
    yield
    # TODO(M1): cancel worker task, close pool.


app = FastAPI(title="insta-dm-automation", lifespan=lifespan)
app.include_router(webhook.router)
app.include_router(tasks.router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
