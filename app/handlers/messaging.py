# app/handlers/messaging.py — inbound DMs and story replies: save the contact and restart the 24h window.
from typing import Any

import asyncpg

from app.db.contacts import touch_window, upsert_contact
from app.db.messages import log_message


async def handle_message(pool: asyncpg.Pool, account_id: str, payload: dict[str, Any]) -> str:
    sender = (payload.get("sender") or {}).get("id")
    if not sender:
        return "ignored"
    contact_id = await upsert_contact(pool, account_id, str(sender), None)
    await touch_window(pool, contact_id)
    msg = payload.get("message") or {}
    await log_message(pool, contact_id, "in", "story_reply" if msg.get("reply_to", {}).get("story") else "text",
                      msg.get("text"))
    return "done"
