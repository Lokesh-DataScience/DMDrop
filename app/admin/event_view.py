# app/admin/event_view.py — turn a stored webhook event into readable rows for the Logs tab.
# Pure functions: a short summary of what happened (who, what they wrote, where), then every other
# field flattened as "label: value", so nobody has to read raw JSON on a phone.
from datetime import UTC, datetime
from typing import Any

from app.lib.timefmt import fmt_ist

Row = tuple[str, str]

LABELS = {
    "entry_id": "Account / Page ID", "entry_time": "Received", "field": "Field",
    "value.id": "Comment ID", "value.text": "Comment", "value.message": "Comment",
    "value.from.username": "From", "value.from.name": "From", "value.from.id": "From ID",
    "value.media.id": "Post ID", "value.media.media_product_type": "Post type",
    "value.parent_id": "Reply to comment", "value.item": "Item", "value.verb": "Action",
    "value.post_id": "Post ID", "value.comment_id": "Comment ID", "value.created_time": "Created",
    "sender.id": "From ID", "recipient.id": "To ID", "timestamp": "Time",
    "message.text": "Message", "message.mid": "Message ID", "message.is_echo": "Sent by us",
    "postback.title": "Button", "postback.payload": "Button action", "postback.mid": "Message ID",
}
VERBS = {"add": "added", "edited": "edited", "remove": "removed", "hide": "hidden", "unhide": "unhidden"}
TIME_KEYS = {"entry_time", "value.created_time", "timestamp"}


def _flatten(obj: Any, prefix: str = "") -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out += _flatten(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(obj, list):
        if not obj:
            out.append((prefix, "(none)"))
        for i, v in enumerate(obj, 1):
            out += _flatten(v, f"{prefix}.{i}")
    else:
        out.append((prefix, obj))
    return out


def _time(v: Any) -> str:
    """Meta sends Unix seconds (changes) or milliseconds (messaging)."""
    try:
        n = float(v)
    except (TypeError, ValueError):
        return str(v)
    if n > 1e11:
        n /= 1000
    return fmt_ist(datetime.fromtimestamp(n, UTC), "%d %b %I:%M:%S %p") + " IST"


def _show(key: str, v: Any) -> str:
    if key in TIME_KEYS:
        return _time(v)
    if isinstance(v, bool):
        return "yes" if v else "no"
    if key == "value.verb":
        return VERBS.get(str(v), str(v))
    return "" if v is None else str(v)


def _label(key: str) -> str:
    if key in LABELS:
        return LABELS[key]
    last = key.removeprefix("value.").replace(".", " › ").replace("_", " ")
    return last[:1].upper() + last[1:]


def summary(etype: str, payload: dict[str, Any]) -> list[Row]:
    """The few lines that say what happened."""
    flat = dict(_flatten(payload))
    if etype == "feed":
        keys = ["value.from.name", "value.message", "value.item", "value.verb", "value.post_id", "value.created_time"]
    elif etype == "comments":
        keys = ["value.from.username", "value.text", "value.media.id", "entry_time"]
    elif etype == "message":
        keys = ["sender.id", "message.text", "message.is_echo", "timestamp"]
    elif etype == "postback":
        keys = ["sender.id", "postback.title", "postback.payload", "timestamp"]
    else:
        keys = ["sender.id", "entry_time", "timestamp"]
    rows: list[Row] = []
    seen: set[str] = set()
    for k in keys:
        if k in flat and _label(k) not in seen:
            seen.add(_label(k))
            rows.append((_label(k), _show(k, flat[k])))
    return rows


def details(payload: dict[str, Any]) -> list[Row]:
    """Every field, flattened and labelled."""
    return [(_label(k), _show(k, v)) for k, v in _flatten(payload)]


def own_activity(etype: str, payload: dict[str, Any]) -> str | None:
    """A short label when the event is our own account's doing (our reply, our reaction, our DM), else None.
    Meta echoes these back to us; the worker skips them, so the panel shows one line instead of details."""
    msg = payload.get("message")
    if etype == "message" and isinstance(msg, dict) and msg.get("is_echo"):
        return "DM sent"
    value = payload.get("value")
    if not isinstance(value, dict):
        return None
    author = (value.get("from") or {}).get("id") if isinstance(value.get("from"), dict) else None
    if not author or str(author) != str(payload.get("entry_id")):
        return None
    if etype == "comments":
        return "Comment reply sent"
    item = value.get("item")
    if item == "comment":
        return "Comment reply sent" if value.get("verb") in (None, "add") else f"Your comment {VERBS.get(str(value.get('verb')), value.get('verb'))}"
    if item == "reaction":
        return "Your Page reacted"
    return f"Your Page: {item or etype}"
