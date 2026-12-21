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


def comment_key(etype: str, payload: dict[str, Any]) -> str | None:
    """The id of the comment this event is about (a user's comment, or our own reply)."""
    value = payload.get("value")
    if not isinstance(value, dict):
        return None
    if etype == "comments":
        return str(value["id"]) if value.get("id") else None
    if etype == "feed" and value.get("item") == "comment" and value.get("comment_id"):
        return str(value["comment_id"])
    return None


def reply_parent(etype: str, payload: dict[str, Any]) -> str | None:
    """For our own reply comment: the user comment it answers."""
    value = payload.get("value")
    if not isinstance(value, dict) or own_activity(etype, payload) != "Comment reply sent":
        return None
    parent = value.get("parent_id")
    if not parent and isinstance(value.get("parent"), dict):
        parent = value["parent"].get("id")
    return str(parent) if parent else None


def reply_text(payload: dict[str, Any]) -> str:
    value = payload.get("value") or {}
    return str(value.get("message") or value.get("text") or "")


def merge_replies(events: list[dict[str, Any]], replies: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """One entry per conversation: a user's comment carries our reply ("reply" key), and the echo of our
    reply is dropped. `events` need type, payload (dict), own; `replies` maps comment_id to the
    comment_replies row (replied_at, public_reply_id)."""
    ours = {r["public_reply_id"] for r in replies.values() if r.get("public_reply_id")}
    echoes: dict[str, dict[str, Any]] = {}
    for e in events:
        parent = reply_parent(e["type"], e["payload"])
        if parent:
            echoes.setdefault(parent, e)
    used: set[int] = set()
    out: list[dict[str, Any]] = []
    for e in events:
        key = None if e.get("own") else comment_key(e["type"], e["payload"])
        if key and (key in replies or key in echoes):
            echo = echoes.get(key)
            row = replies.get(key) or {}
            if echo is not None:
                used.add(id(echo))
            e["reply"] = {"text": reply_text(echo["payload"]) if echo else "",
                          "at": row.get("replied_at") or (echo["created_at"] if echo else None),
                          "dm": e["type"] == "comments" and key in replies,
                          "public": bool(row.get("public_reply_id")) or echo is not None}
        out.append(e)
    out = [e for e in out if id(e) not in used and not (
        e.get("own") == "Comment reply sent" and comment_key(e["type"], e["payload"]) in ours)]
    return _fold_dms(out)


def _user_of(etype: str, payload: dict[str, Any]) -> str | None:
    """Who the person is in a user's event (commenter, button tapper, message sender)."""
    if etype == "comments":
        value = payload.get("value") or {}
        sender = value.get("from") if isinstance(value, dict) else None
        return str(sender["id"]) if isinstance(sender, dict) and sender.get("id") else None
    if etype in ("postback", "message"):
        sender = payload.get("sender") or {}
        return str(sender["id"]) if sender.get("id") else None
    return None


def _fold_dms(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Our outgoing DMs (Instagram echoes) join the latest earlier event from the same person: the comment
    that triggered the DM, or the button tap that sent the resource. Echoes never show on their own.
    `events` is newest first, so the triggering event comes after the echo in the list."""
    out: list[dict[str, Any]] = []
    for i, e in enumerate(events):
        if e.get("own") != "DM sent":
            out.append(e)
            continue
        to = str((e["payload"].get("recipient") or {}).get("id") or "")
        for target in events[i + 1:]:
            if not target.get("own") and _user_of(target["type"], target["payload"]) == to:
                text = str((e["payload"].get("message") or {}).get("text") or "")
                target.setdefault("dms", []).insert(0, text)
                break
    return out
