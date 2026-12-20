# tests/test_fb_comment.py — Facebook Page keyword comment -> one rotating public reply.
import os
import uuid
from typing import Any

import asyncpg
import pytest

from app.db.accounts import ensure_account
from app.handlers.fb_comment import handle_fb_comment, parse_fb_comment
from app.meta.errors import RateLimited
from app.queue.enqueue import parse_webhook

PAGE = "page-1"


def _payload(cid: str, text: str = "Guide please", sender: str = "fbuser", verb: str = "add",
             item: str = "comment") -> dict[str, Any]:
    return {"field": "feed", "value": {"item": item, "verb": verb, "comment_id": cid, "post_id": "p1",
                                       "message": text, "from": {"id": sender, "name": "Ravi Kumar"}}}


def test_parse() -> None:
    c = parse_fb_comment(_payload("c1"))
    assert c is not None and (c.comment_id, c.post_id, c.first_name) == ("c1", "p1", "Ravi")
    assert parse_fb_comment(_payload("c1", verb="edited")) is None
    assert parse_fb_comment(_payload("c1", item="post")) is None
    assert parse_fb_comment({"value": {}}) is None


def test_feed_events_get_stable_ids() -> None:
    body = {"object": "page", "entry": [{"id": PAGE, "time": 1, "changes": [_payload("c9")]}]}
    [e] = parse_webhook(body)
    assert e.type == "feed" and e.external_id == "feed:comment:add:c9"
    edited = {"object": "page", "entry": [{"id": PAGE, "changes": [_payload("c9", verb="edited")]}]}
    assert parse_webhook(edited)[0].external_id == "feed:comment:edited:c9"


class FakeFb:
    def __init__(self, fail: Exception | None = None) -> None:
        self.replies: list[tuple[str, str]] = []
        self.fail = fail

    async def reply_to_fb_comment(self, comment_id: str, text: str) -> dict[str, Any]:
        if self.fail:
            raise self.fail
        self.replies.append((comment_id, text))
        return {"id": "r1"}


DB = os.environ.get("TEST_DATABASE_URL")
db = pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL")


async def _setup() -> tuple[asyncpg.Pool, str]:
    pool = await asyncpg.create_pool(DB, statement_cache_size=0)
    assert pool is not None
    acct = await ensure_account(pool, "own-" + uuid.uuid4().hex[:8])
    await pool.execute("insert into rules (account_id, trigger_type, keyword, resource_name, resource_url) "
                       "values ($1, 'fb_comment', 'guide', '', '')", acct)
    for i in range(3):
        await pool.execute("insert into reply_variants (account_id, pool, body) values ($1, 'fb_reply', $2)",
                           acct, f"thanks{i} {{first_name}}")
    return pool, acct


@db
async def test_keyword_comment_gets_one_rotating_reply() -> None:
    pool, acct = await _setup()
    fb = FakeFb()
    ids = ["c-" + uuid.uuid4().hex for _ in range(4)]
    for cid in ids:
        assert await handle_fb_comment(pool, fb, acct, PAGE, _payload(cid), 0) == "done"
    assert await handle_fb_comment(pool, fb, acct, PAGE, _payload(ids[0]), 0) == "ignored"  # redelivery
    texts = [t for _, t in fb.replies]
    assert len(texts) == 4 and all(t.endswith("Ravi") for t in texts)
    assert len(set(texts[:3])) == 3 and texts[2] != texts[3]
    await pool.close()


@db
async def test_ignores_non_keyword_own_and_instagram_rules() -> None:
    pool, acct = await _setup()
    fb = FakeFb()
    assert await handle_fb_comment(pool, fb, acct, PAGE, _payload("c-" + uuid.uuid4().hex, "nice"), 0) == "ignored"
    assert await handle_fb_comment(pool, fb, acct, PAGE, _payload("c-" + uuid.uuid4().hex, sender=PAGE), 0) \
        == "ignored"
    await pool.execute("update rules set trigger_type = 'comment' where account_id = $1", acct)
    assert await handle_fb_comment(pool, fb, acct, PAGE, _payload("c-" + uuid.uuid4().hex), 0) == "ignored"
    assert fb.replies == []
    await pool.close()


@db
async def test_retryable_error_releases_claim() -> None:
    pool, acct = await _setup()
    cid = "c-" + uuid.uuid4().hex
    with pytest.raises(RateLimited):
        await handle_fb_comment(pool, FakeFb(RateLimited(400, 4, None, "x")), acct, PAGE, _payload(cid), 0)
    assert await handle_fb_comment(pool, FakeFb(), acct, PAGE, _payload(cid), 0) == "done"
    await pool.close()
