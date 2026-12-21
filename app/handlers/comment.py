# app/handlers/comment.py — Milestone 3: keyword comments get a rotating public reply and one rotating
# private reply with a button. The button's postback (Milestone 4) is what eventually delivers the resource.
# This handler never sends the resource itself.
import asyncio
import logging
import random
import time
from dataclasses import dataclass
from typing import Any

import asyncpg

from app.db.contacts import merge_fields, update_tags, upsert_contact
from app.db.leads import reset_nudges
from app.db.messages import log_message
from app.db.rules import active_rules
from app.db.variants import next_variant
from app.lib.logging import log
from app.lib.timefmt import now_ist
from app.meta.errors import GraphError, PermanentError
from app.meta.graph_client import Messenger
from app.rules.matcher import Rule, match_rule
from app.variants.render import render_button, render_text

logger = logging.getLogger("comment")
PRIVATE_REPLY_MAX_AGE_S = 7 * 24 * 3600
POSTBACK_SEND_RESOURCE = "SEND_RESOURCE"


@dataclass(frozen=True)
class CommentInfo:
    comment_id: str
    text: str
    from_id: str
    username: str | None
    media_id: str | None
    created_s: float | None


@dataclass(frozen=True)
class CommentSettings:
    fallback_text: str              # used only if a rule has no DM variants at all
    test_media_id: str | None
    jitter_max_s: float = 4.0       # small random pause before the public reply, to look less robotic


def parse_comment(payload: dict[str, Any]) -> CommentInfo | None:
    """Pure. None if the payload isn't a usable comment."""
    v = payload.get("value") or {}
    cid, sender = v.get("id"), (v.get("from") or {})
    if not cid or not sender.get("id"):
        return None
    t = payload.get("entry_time")
    created = float(t) / (1000 if t > 1e12 else 1) if isinstance(t, (int, float)) else None
    return CommentInfo(str(cid), str(v.get("text") or ""), str(sender["id"]), sender.get("username"),
                       (v.get("media") or {}).get("id"), created)


def skip_reason(c: CommentInfo, test_media_id: str | None, now: float) -> str | None:
    """Pure. Why we won't reply, or None to go ahead."""
    if test_media_id and c.media_id != test_media_id:
        return "not_test_media"
    if c.created_s is not None and now - c.created_s > PRIVATE_REPLY_MAX_AGE_S:
        return "older_than_7_days"
    return None


def postback_payload(rule_id: str) -> str:
    return f"{POSTBACK_SEND_RESOURCE}:{rule_id}"


async def _send_private(pool: asyncpg.Pool, messenger: Messenger, account_id: str, contact_id: str,
                        c: CommentInfo, rule: Rule, cfg: CommentSettings) -> None:
    v = await next_variant(pool, account_id, rule.id, "dm")
    text = render_text(v.body if v else cfg.fallback_text, None, rule.resource_name)
    button = (render_button(v.button_label if v else None, rule.resource_name), postback_payload(rule.id))
    try:
        await messenger.send_private_reply(c.comment_id, text, button)
    except PermanentError as err:
        # Nothing was delivered, so a plain-text reply is still our one allowed message.
        log(logger, "button reply rejected, sending text only", logging.WARNING, code=err.code, error=err.message)
        await messenger.send_private_reply(c.comment_id, text)
    await log_message(pool, contact_id, "out", "private_reply", text, 200, v.id if v else None)


async def _send_public(pool: asyncpg.Pool, messenger: Messenger, account_id: str, contact_id: str,
                       c: CommentInfo, rule: Rule, cfg: CommentSettings) -> None:
    v = await next_variant(pool, account_id, rule.id, "public")
    if v is None:
        return
    text = render_text(v.body, None, rule.resource_name)
    if cfg.jitter_max_s > 0:
        await asyncio.sleep(random.uniform(0.5, cfg.jitter_max_s))
    try:
        out = await messenger.reply_to_comment(c.comment_id, text)
    except GraphError as err:  # public reply is best effort: the DM already went out
        log(logger, "public reply failed", logging.WARNING, comment_id=c.comment_id, error=err.message)
        await log_message(pool, contact_id, "out", "public_reply_failed", text, err.status, v.id)
        return
    await pool.execute("update comment_replies set public_reply_id = $2 where comment_id = $1",
                       c.comment_id, str(out.get("id") or ""))
    await log_message(pool, contact_id, "out", "public_reply", text, 200, v.id)


async def handle_comment(pool: asyncpg.Pool, messenger: Messenger, account_id: str, payload: dict[str, Any],
                         cfg: CommentSettings) -> str:
    c = parse_comment(payload)
    if c is None:
        log(logger, "comment payload unusable", logging.WARNING)
        return "ignored"
    reason = skip_reason(c, cfg.test_media_id, time.time())
    if reason:
        log(logger, "comment skipped", comment_id=c.comment_id, reason=reason)
        return "ignored"
    rule = match_rule(c.text, c.media_id, await active_rules(pool, account_id))
    if rule is None:
        log(logger, "comment skipped", comment_id=c.comment_id, reason="no_keyword_match")
        return "ignored"

    contact_id = await upsert_contact(pool, account_id, c.from_id, c.username)
    await log_message(pool, contact_id, "in", "comment", c.text)
    await update_tags(pool, contact_id, ["commented", *rule.tags])
    now_iso = now_ist().isoformat(timespec="seconds")  # stored with +05:30
    await merge_fields(
        pool, contact_id,
        {"last_keyword": rule.keyword, "last_media_id": c.media_id, "last_comment_at": now_iso},
        {"first_keyword": rule.keyword, "first_media_id": c.media_id, "first_seen_at": now_iso},
    )

    # Claim before sending: at most one private reply per comment, even on redelivery or racing workers.
    claimed = await pool.fetchval(
        """insert into comment_replies (comment_id, contact_id, rule_id) values ($1, $2, $3::uuid)
           on conflict (comment_id) do nothing returning comment_id""",
        c.comment_id, contact_id, rule.id,
    )
    if claimed is None:
        log(logger, "already replied", comment_id=c.comment_id)
        return "ignored"

    try:
        await _send_private(pool, messenger, account_id, contact_id, c, rule, cfg)
    except GraphError as err:
        await log_message(pool, contact_id, "out", "private_reply_failed", None, err.status)
        if err.retryable:  # nothing was sent: release the claim so the worker's retry can send it
            await pool.execute("delete from comment_replies where comment_id = $1", c.comment_id)
        raise
    log(logger, "private reply sent", comment_id=c.comment_id, rule_id=rule.id, keyword=rule.keyword)
    await reset_nudges(pool, contact_id, rule.id)
    await _send_public(pool, messenger, account_id, contact_id, c, rule, cfg)
    return "done"
