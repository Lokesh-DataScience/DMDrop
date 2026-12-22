# app/main.py — FastAPI app. On a long-running host, lifespan starts the queue worker loop.
import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.admin import analytics_routes
from app.admin import routes as admin
from app.analytics import fb_sync
from app.analytics import sync as ig_sync
from app.api import tasks, webhook
from app.config import get_settings
from app.db.accounts import ensure_account
from app.db.client import create_pool
from app.handlers.comment import CommentSettings
from app.lib.logging import log, setup_logging
from app.meta.graph_client import GraphClient
from app.queue.worker import WorkerDeps, run_forever

logger = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    setup_logging()
    s = get_settings()
    app.state.pool = None
    app.state.deps = None
    app.state.analytics = {}
    tasks_running: list[asyncio.Task[None]] = []
    http = httpx.AsyncClient(timeout=httpx.Timeout(15.0))
    if s.database_url is not None:
        pool = await create_pool(s.database_url.get_secret_value())
        app.state.pool = pool
        log(logger, "database connected")
        sender = s.fb_page_id if s.meta_login_type == "facebook" else s.ig_account_id
        graph = GraphClient(http, s.ig_access_token.get_secret_value(), s.graph_api_version, sender or "",
                            s.meta_login_type)
        log(logger, "graph client ready", login_type=s.meta_login_type, version=s.graph_api_version)
        account_id = await ensure_account(pool, s.ig_account_id)
        fb = None
        if s.fb_page_id and s.fb_page_token is not None:
            fb = GraphClient(http, s.fb_page_token.get_secret_value(), s.graph_api_version, s.fb_page_id, "facebook")
            log(logger, "facebook page replies enabled", page_id=s.fb_page_id)
        app.state.deps = WorkerDeps(pool, graph, s.ig_account_id, account_id,
                                    CommentSettings(s.private_reply_text, s.test_media_id or None,
                                                    s.public_reply_jitter_max_s),
                                    fb, s.fb_page_id if fb else None)
        ig_source = ig_sync.InsightsSource(graph, s.ig_account_id, account_id)
        app.state.analytics["instagram"] = ig_sync.Job(ig_sync.SYNC_KEY, partial(ig_sync.sync, pool, ig_source))
        if fb is not None and s.fb_page_id:
            fb_source = fb_sync.PageSource(fb, s.fb_page_id, account_id)
            app.state.analytics["facebook"] = ig_sync.Job(fb_sync.SYNC_KEY, partial(fb_sync.sync, pool, fb_source))
        if s.run_worker_loop:
            tasks_running = [asyncio.create_task(run_forever(app.state.deps, s.worker_poll_seconds)),
                             asyncio.create_task(ig_sync.run_forever(pool, list(app.state.analytics.values())))]
    else:
        log(logger, "DATABASE_URL not set: webhooks are verified and logged but not stored", logging.WARNING)
    yield
    for task in tasks_running:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    await http.aclose()
    if app.state.pool is not None:
        await app.state.pool.close()
    app.state.pool = None
    app.state.deps = None


app = FastAPI(title="insta-dm-automation", lifespan=lifespan)
app.include_router(webhook.router)
app.include_router(tasks.router)
app.include_router(admin.router)
app.include_router(analytics_routes.router)


@app.exception_handler(admin.NeedLogin)
async def _need_login(_r: Request, _e: Exception) -> Response:
    return RedirectResponse("/admin/login", status_code=303)


@app.exception_handler(admin.Forbidden)
async def _forbidden(_r: Request, _e: Exception) -> Response:
    return HTMLResponse("Not available.", status_code=403)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
