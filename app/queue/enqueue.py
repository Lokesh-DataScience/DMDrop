# app/queue/enqueue.py — flatten a webhook payload into events rows; ON CONFLICT (external_id) DO NOTHING.
import hashlib
import json
from dataclasses import dataclass
from typing import Any

import asyncpg


@dataclass(frozen=True)
class ParsedEvent:
    external_id: str
    type: str
    payload: dict[str, Any]


def _fingerprint(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:32]


def _messaging_event(entry_id: str, item: dict[str, Any]) -> ParsedEvent:
    if "postback" in item:
        etype, mid = "postback", item["postback"].get("mid")
    elif "message" in item:
        etype, mid = "message", item["message"].get("mid")
    elif "read" in item:
        etype, mid = "read", item["read"].get("mid")
    else:
        etype, mid = "messaging_other", None
    ext = f"{etype}:{mid}" if mid else f"{etype}:{_fingerprint(item)}"
    return ParsedEvent(ext, etype, {"entry_id": entry_id, **item})


def _change_event(entry_id: str, entry_time: Any, change: dict[str, Any]) -> ParsedEvent:
    field = str(change.get("field", "unknown"))
    value = change.get("value") or {}
    obj_id = value.get("id") if isinstance(value, dict) else None
    if field == "feed" and isinstance(value, dict):  # Facebook Page: id the comment or post, per action
        target = value.get("comment_id") or value.get("post_id")
        obj_id = f"{value.get('item')}:{value.get('verb')}:{target}" if target else None
    ext = f"{field}:{obj_id}" if obj_id else f"{field}:{_fingerprint(change)}"
    return ParsedEvent(ext, field, {"entry_id": entry_id, "entry_time": entry_time, "field": field, "value": value})


def parse_webhook(body: dict[str, Any]) -> list[ParsedEvent]:
    """Pure. One webhook POST can batch several entries, each with several changes or messages."""
    events: list[ParsedEvent] = []
    for entry in body.get("entry") or []:
        entry_id = str(entry.get("id", ""))
        for change in entry.get("changes") or []:
            events.append(_change_event(entry_id, entry.get("time"), change))
        for item in entry.get("messaging") or []:
            events.append(_messaging_event(entry_id, item))
    return events


def wait_seconds(event: ParsedEvent, comment_delay_s: float) -> float:
    """Pure. How long an event stays pending: other people's new comments wait, everything else runs at once."""
    value = event.payload.get("value")
    if not isinstance(value, dict):
        return 0.0
    new_comment = event.type == "comments" or (
        event.type == "feed" and value.get("item") == "comment" and value.get("verb") == "add")
    author = (value.get("from") or {}).get("id")
    own = bool(author) and str(author) == event.payload.get("entry_id")
    return comment_delay_s if new_comment and not own else 0.0


async def store_events(pool: asyncpg.Pool, events: list[ParsedEvent], comment_delay_s: float = 0.0) -> int:
    """Insert, dropping duplicates by external_id. Returns how many were new.
    The wait is stored in the row (next_attempt_at), so it survives restarts and never blocks the worker."""
    if not events:
        return 0
    rows = await pool.fetch(
        """
        insert into events (external_id, type, payload, next_attempt_at)
        select e.external_id, e.type, e.payload, now() + make_interval(secs => e.wait_s)
        from unnest($1::text[], $2::text[], $3::jsonb[], $4::float8[]) as e(external_id, type, payload, wait_s)
        on conflict (external_id) do nothing
        returning id
        """,
        [e.external_id for e in events],
        [e.type for e in events],
        [json.dumps(e.payload) for e in events],
        [wait_seconds(e, comment_delay_s) for e in events],
    )
    return len(rows)
