# app/handlers/fb_comment.py — Facebook Page: keyword comment -> one rotating public reply under it.
# No DMs and no contact records: only the comment id is stored, to never reply twice.
import asyncio
import logging
import random
from dataclasses import dataclass
from typing import Any, Protocol

import asyncpg

from app.db.rules import active_rules
from app.db.variants import next_variant
from app.gate.follow_gate import first_name_of
from app.lib.logging import log
from app.meta.errors import GraphError
from app.rules.matcher import match_rule
from app.variants.render import render_text

logger = logging.getLogger("fb_comment")
FB_TRIGGER = "fb_comment"
FB_POOL = "fb_reply"


class FbReplier(Protocol):
    async def reply_to_fb_comment(self, comment_id: str, text: str) -> dict[str, Any]: ...


@dataclass(frozen=True)
class FbComment:
    comment_id: str
    post_id: str | None
    text: str
    from_id: str | None
    first_name: str | None


def parse_fb_comment(payload: dict[str, Any]) -> FbComment | None:
    """Pure. Only newly added comments; edits, deletes, posts and reactions return None."""
    v = payload.get("value") or {}
    if v.get("item") != "comment" or v.get("verb") != "add" or not v.get("comment_id"):
        return None
    sender = v.get("from") or {}
    return FbComment(str(v["comment_id"]), v.get("post_id"), str(v.get("message") or ""),
                     str(sender["id"]) if sender.get("id") else None, first_name_of(sender.get("name")))


async def handle_fb_comment(pool: asyncpg.Pool, fb: FbReplier, account_id: str, page_id: str,
                            payload: dict[str, Any], jitter_max_s: float = 4.0) -> str:
    c = parse_fb_comment(payload)
    if c is None:
        v = payload.get("value") or {}
        log(logger, "fb event skipped", reason="not_a_new_comment", item=v.get("item"), verb=v.get("verb"))
        return "ignored"
    if c.from_id == page_id:  # our own replies come back as comments too
        log(logger, "fb comment skipped", comment_id=c.comment_id, reason="posted_by_page")
        return "ignored"
    rule = match_rule(c.text, c.post_id, await active_rules(pool, account_id, FB_TRIGGER))
    if rule is None:
        log(logger, "fb comment skipped", comment_id=c.comment_id, reason="no_keyword_match")
        return "ignored"
    claimed = await pool.fetchval(
        """insert into comment_replies (comment_id, rule_id) values ($1, $2::uuid)
           on conflict (comment_id) do nothing returning comment_id""", c.comment_id, rule.id)
    if claimed is None:
        log(logger, "fb comment skipped", comment_id=c.comment_id, reason="already_replied")
        return "ignored"
    v = await next_variant(pool, account_id, rule.id, FB_POOL)
    if v is None:
        log(logger, "no Facebook reply texts; add some in the panel", logging.WARNING, rule_id=rule.id)
        return "ignored"
    text = render_text(v.body, c.first_name, rule.resource_name)
    if jitter_max_s > 0:
        await asyncio.sleep(random.uniform(0.5, jitter_max_s))
    try:
        out = await fb.reply_to_fb_comment(c.comment_id, text)
    except GraphError as err:
        if err.retryable:
            await pool.execute("delete from comment_replies where comment_id = $1", c.comment_id)
        raise
    await pool.execute("update comment_replies set public_reply_id = $2 where comment_id = $1",
                       c.comment_id, str(out.get("id") or ""))
    log(logger, "fb comment replied", comment_id=c.comment_id, rule_id=rule.id, variant_id=v.id)
    return "done"
