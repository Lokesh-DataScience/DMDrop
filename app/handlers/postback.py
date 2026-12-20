# app/handlers/postback.py — button taps. SEND_RESOURCE and FOLLOW_CHECK both go through resource_sender.
import logging
from typing import Any

import asyncpg

from app.db.contacts import touch_window, update_tags, upsert_contact
from app.db.messages import log_message
from app.db.rules import get_rule
from app.delivery.resource_sender import POSTBACK_FOLLOW_CHECK, Recipient, request_resource
from app.handlers.comment import POSTBACK_SEND_RESOURCE
from app.lib.logging import log
from app.meta.graph_client import Messenger

logger = logging.getLogger("postback")


def parse_postback(payload: dict[str, Any]) -> tuple[str, str, str] | None:
    """Pure. (sender igsid, action, rule id) or None."""
    sender = (payload.get("sender") or {}).get("id")
    raw = str((payload.get("postback") or {}).get("payload") or "")
    action, _, rule_id = raw.partition(":")
    if not sender or action not in (POSTBACK_SEND_RESOURCE, POSTBACK_FOLLOW_CHECK) or not rule_id:
        return None
    return str(sender), action, rule_id


async def handle_postback(pool: asyncpg.Pool, messenger: Messenger, account_id: str,
                          payload: dict[str, Any]) -> str:
    parsed = parse_postback(payload)
    if parsed is None:
        log(logger, "unknown postback", logging.WARNING, payload=str(payload.get("postback") or {})[:200])
        return "ignored"
    igsid, action, rule_id = parsed
    contact_id = await upsert_contact(pool, account_id, igsid, None)
    await touch_window(pool, contact_id)
    await log_message(pool, contact_id, "in", "postback", action)
    await update_tags(pool, contact_id, ["clicked"])
    rule = await get_rule(pool, account_id, rule_id)
    if rule is None:
        log(logger, "postback for unknown rule", logging.WARNING, rule_id=rule_id)
        return "ignored"
    outcome = await request_resource(pool, messenger, account_id, Recipient(contact_id, igsid), rule)
    log(logger, "postback handled", action=action, outcome=outcome, contact_id=contact_id)
    return "done"
