# tests/test_comment_handler.py — pure parts always run; DB parts run when TEST_DATABASE_URL is set.
import itertools
import json
import os
import time
import uuid
from typing import Any

import asyncpg
import pytest

from app.db.accounts import ensure_account
from app.handlers.comment import CommentInfo, CommentSettings, handle_comment, parse_comment, skip_reason
from app.meta.errors import PermanentError, RateLimited

NOW = 1_800_000_000.0


def _payload(cid: str, t: float = NOW, media: str = "m1") -> dict[str, Any]:
    return {"entry_time": t, "field": "comments",
            "value": {"id": cid, "text": "Send the GUIDE pls", "from": {"id": "u1", "username": "a"}, "media": {"id": media}}}


def test_parse_comment() -> None:
    c = parse_comment(_payload("c1"))
    assert c == CommentInfo("c1", "Send the GUIDE pls", "u1", "a", "m1", NOW)
    assert parse_comment({"value": {"id": "c1"}}) is None
    assert parse_comment(_payload("c1", t=NOW * 1000)).created_s == NOW  # type: ignore[union-attr]


def test_skip_reasons() -> None:
    c = parse_comment(_payload("c1"))
    assert c is not None
    assert skip_reason(c, None, NOW + 60) is None
    assert skip_reason(c, "other", NOW) == "not_test_media"
    assert skip_reason(c, "m1", NOW) is None
    assert skip_reason(c, None, NOW + 8 * 86400) == "older_than_7_days"


class FakeMessenger:
    def __init__(self, fail: Exception | None = None, fail_button: bool = False) -> None:
        self.calls: list[tuple[str, str, tuple[str, str] | None]] = []
        self.public: list[tuple[str, str]] = []
        self.fail, self.fail_button = fail, fail_button

    async def send_private_reply(self, comment_id: str, text: str,
                                 button: tuple[str, str] | None = None) -> dict[str, Any]:
        self.calls.append((comment_id, text, button))
        if self.fail:
            raise self.fail
        if self.fail_button and button:
            raise PermanentError(400, 100, None, "template not allowed")
        return {"recipient_id": "u1", "message_id": "mid"}

    async def reply_to_comment(self, comment_id: str, text: str) -> dict[str, Any]:
        self.public.append((comment_id, text))
        return {"id": "pub1"}


CFG = CommentSettings("fallback text", None, 0)


DB = os.environ.get("TEST_DATABASE_URL")
db = pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL to a scratch Postgres with migrations applied")


async def _setup(with_variants: bool = True) -> tuple[asyncpg.Pool, str]:
    pool = await asyncpg.create_pool(DB, statement_cache_size=0)
    assert pool is not None
    acct = await ensure_account(pool, "own-" + uuid.uuid4().hex[:8])
    await pool.execute(
        """insert into rules (account_id, trigger_type, keyword, match_mode, resource_name, resource_url)
           values ($1, 'comment', 'guide', 'word', 'the guide', 'https://example.com/g')""", acct)
    if with_variants:
        for i in range(3):
            await pool.execute("insert into reply_variants (account_id, pool, body, button_label) "
                               "values ($1, 'dm', $2, 'Send it')", acct, f"dm{i} {{resource}}")
        await pool.execute("insert into reply_variants (account_id, pool, body) values ($1, 'public', 'Check DMs')",
                           acct)
    return pool, acct


@db
async def test_replies_once_even_when_redelivered() -> None:
    pool, acct = await _setup()
    m = FakeMessenger()
    cid = "c-" + uuid.uuid4().hex
    assert await handle_comment(pool, m, acct, _payload(cid, time.time()), CFG) == "done"
    assert await handle_comment(pool, m, acct, _payload(cid, time.time()), CFG) == "ignored"
    assert len(m.calls) == 1
    _, text, button = m.calls[0]
    assert text.startswith("dm") and text.endswith("the guide")
    assert button is not None and button[1].startswith("SEND_RESOURCE:")
    assert m.public == [(cid, "Check DMs")]
    await pool.close()


@db
async def test_retryable_error_releases_claim() -> None:
    pool, acct = await _setup()
    cid = "c-" + uuid.uuid4().hex
    with pytest.raises(RateLimited):
        await handle_comment(pool, FakeMessenger(RateLimited(400, 4, None, "x")), acct,
                             _payload(cid, time.time()), CFG)
    assert await handle_comment(pool, FakeMessenger(), acct, _payload(cid, time.time()), CFG) == "done"
    await pool.close()


@db
async def test_permanent_error_keeps_claim() -> None:
    pool, acct = await _setup()
    cid = "c-" + uuid.uuid4().hex
    with pytest.raises(PermanentError):
        await handle_comment(pool, FakeMessenger(PermanentError(400, 10, None, "x")), acct,
                             _payload(cid, time.time()), CFG)
    m = FakeMessenger()
    assert await handle_comment(pool, m, acct, _payload(cid, time.time()), CFG) == "ignored"
    assert m.calls == []
    await pool.close()


@db
async def test_non_keyword_comment_ignored() -> None:
    pool, acct = await _setup()
    m = FakeMessenger()
    p = _payload("c-" + uuid.uuid4().hex, time.time())
    p["value"]["text"] = "nice reel"
    assert await handle_comment(pool, m, acct, p, CFG) == "ignored"
    assert m.calls == [] and m.public == []
    await pool.close()


@db
async def test_dm_variants_rotate_without_repeats() -> None:
    pool, acct = await _setup()
    m = FakeMessenger()
    for _ in range(6):
        await handle_comment(pool, m, acct, _payload("c-" + uuid.uuid4().hex, time.time()), CFG)
    texts = [t for _, t, _ in m.calls]
    assert sorted(texts[:3]) == sorted(texts[3:]) and len(set(texts[:3])) == 3
    assert all(a != b for a, b in itertools.pairwise(texts))
    await pool.close()


@db
async def test_button_rejected_falls_back_to_text_and_no_variants_uses_fallback() -> None:
    pool, acct = await _setup(with_variants=False)
    m = FakeMessenger(fail_button=True)
    assert await handle_comment(pool, m, acct, _payload("c-" + uuid.uuid4().hex, time.time()), CFG) == "done"
    assert [b is None for _, _, b in m.calls] == [False, True]
    assert m.calls[1][1] == "fallback text"
    assert m.public == []  # no public variants -> no public reply
    await pool.close()


@db
async def test_tags_and_custom_fields_saved() -> None:
    pool, acct = await _setup()
    await pool.execute("update rules set tags = '{guide,lead-magnet}' where account_id = $1", acct)
    p1 = _payload("c-" + uuid.uuid4().hex, time.time(), media="post-A")
    p2 = _payload("c-" + uuid.uuid4().hex, time.time(), media="post-B")
    await handle_comment(pool, FakeMessenger(), acct, p1, CFG)
    await handle_comment(pool, FakeMessenger(), acct, p2, CFG)
    row = await pool.fetchrow("select tags, fields from contacts where account_id = $1 and igsid = 'u1'", acct)
    assert row is not None
    assert sorted(row["tags"]) == ["commented", "guide", "lead-magnet"]
    fields = json.loads(row["fields"])
    assert fields["first_media_id"] == "post-A" and fields["last_media_id"] == "post-B"
    assert fields["first_keyword"] == fields["last_keyword"] == "guide"
    assert fields["first_seen_at"] <= fields["last_comment_at"]
    await pool.close()
