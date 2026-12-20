# app/queue/worker.py — claim_events() batch, route by type, mark done/failed with backoff.
# Ignores events authored by our own IG account (prevents reply loops).
import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any

import asyncpg

from app.db.settings import is_paused
from app.handlers.comment import CommentSettings, handle_comment
from app.handlers.fb_comment import FbReplier, handle_fb_comment
from app.handlers.messaging import handle_message
from app.handlers.postback import handle_postback
from app.lib.logging import log
from app.meta.errors import GraphError
from app.meta.graph_client import Messenger

logger = logging.getLogger("worker")
MAX_ATTEMPTS = 5


@dataclass(frozen=True)
class WorkerDeps:
    pool: asyncpg.Pool
    messenger: Messenger
    own_ig_id: str
    account_id: str  # accounts.id (uuid) for own_ig_id
    comment: CommentSettings
    fb: FbReplier | None = None      # set when FB_PAGE_ID and FB_PAGE_TOKEN are configured
    fb_page_id: str | None = None


def is_own_event(payload: dict[str, Any], own_account_id: str) -> bool:
    """Pure. True for events our account authored (echoes), so we never reply to ourselves."""
    if payload.get("message", {}).get("is_echo"):
        return True
    sender = payload.get("sender", {}).get("id")
    if sender and sender == own_account_id:
        return True
    author = (payload.get("value") or {}).get("from", {}).get("id")
    return bool(author and author == own_account_id)


async def _process(row: asyncpg.Record, deps: WorkerDeps) -> str:
    payload = json.loads(row["payload"]) if isinstance(row["payload"], str) else dict(row["payload"])
    if is_own_event(payload, deps.own_ig_id):
        return "ignored"
    log(logger, "event processing", event_id=row["id"], external_id=row["external_id"], type=row["type"])
    if row["type"] in ("comments", "postback", "feed") and await is_paused(deps.pool):
        log(logger, "automation paused, not replying", event_id=row["id"])
        return "ignored"
    if row["type"] == "comments":
        return await handle_comment(deps.pool, deps.messenger, deps.account_id, payload, deps.comment)
    if row["type"] == "postback":
        return await handle_postback(deps.pool, deps.messenger, deps.account_id, payload)
    if row["type"] == "feed":
        if deps.fb is None or deps.fb_page_id is None:
            log(logger, "facebook event ignored: FB_PAGE_ID / FB_PAGE_TOKEN not set", logging.WARNING)
            return "ignored"
        return await handle_fb_comment(deps.pool, deps.fb, deps.account_id, deps.fb_page_id, payload,
                                       deps.comment.jitter_max_s)
    if row["type"] == "message":
        return await handle_message(deps.pool, deps.account_id, payload)
    return "done"  # reads and other types are only logged


async def _mark_failed(pool: asyncpg.Pool, row: asyncpg.Record, exc: Exception, retry: bool) -> None:
    final = not retry or row["attempts"] >= MAX_ATTEMPTS
    await pool.execute(
        """update events set status = $2, last_error = $3,
           next_attempt_at = now() + make_interval(secs => power(2, attempts) * 5)
           where id = $1""",
        row["id"], "failed" if final else "pending", repr(exc)[:500],
    )
    log(logger, "event failed", logging.ERROR, event_id=row["id"], error=repr(exc)[:200], final=final)


async def drain_once(deps: WorkerDeps, batch: int = 10) -> int:
    rows = await deps.pool.fetch("select * from claim_events($1)", batch)
    for row in rows:
        try:
            status = await _process(row, deps)
            await deps.pool.execute("update events set status = $2, last_error = null where id = $1",
                                    row["id"], status)
        except GraphError as exc:
            await _mark_failed(deps.pool, row, exc, retry=exc.retryable)
        except Exception as exc:  # noqa: BLE001 — record and back off, never crash the loop
            await _mark_failed(deps.pool, row, exc, retry=True)
    return len(rows)


async def run_forever(deps: WorkerDeps, poll_seconds: float) -> None:
    log(logger, "worker loop started")
    while True:
        try:
            n = await drain_once(deps)
        except Exception as exc:  # noqa: BLE001 — DB blip; retry after a pause
            log(logger, "drain error", logging.ERROR, error=repr(exc)[:200])
            n = 0
        if n == 0:
            await asyncio.sleep(poll_seconds)
