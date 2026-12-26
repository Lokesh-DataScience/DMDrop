# tests/test_reply_delay.py — new comments wait before being answered; everything else runs at once.
import json
import os
import uuid

import asyncpg
import pytest

from app.queue.enqueue import ParsedEvent, parse_webhook, store_events, wait_seconds

DB = os.environ.get("TEST_DATABASE_URL")


def _change(field: str, value: dict[str, object]) -> ParsedEvent:
    return parse_webhook({"entry": [{"id": "page", "time": 1, "changes": [{"field": field, "value": value}]}]})[0]


def _ig(author: str = "u1") -> ParsedEvent:
    return _change("comments", {"id": uuid.uuid4().hex, "text": "GUIDE", "from": {"id": author}})


def _fb(author: str = "u1", item: str = "comment", verb: str = "add") -> ParsedEvent:
    return _change("feed", {"item": item, "verb": verb, "comment_id": uuid.uuid4().hex, "from": {"id": author}})


def _tap() -> ParsedEvent:
    return parse_webhook({"entry": [{"id": "page", "messaging": [
        {"sender": {"id": "u1"}, "postback": {"mid": uuid.uuid4().hex, "payload": "SEND_RESOURCE:r"}}]}]})[0]


def test_new_comments_wait_on_both_platforms() -> None:
    assert wait_seconds(_ig(), 300) == 300
    assert wait_seconds(_fb(), 300) == 300


def test_everything_else_runs_at_once() -> None:
    for e in (_tap(), _ig("page"), _fb("page"), _fb(verb="edited"), _fb(item="reaction")):
        assert wait_seconds(e, 300) == 0


@pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL")
async def test_comment_is_claimed_only_after_the_wait() -> None:
    async with asyncpg.create_pool(DB, min_size=1, max_size=1) as pool:
        ig, fb, tap = _ig(), _fb(), _tap()
        ids = [e.external_id for e in (ig, fb, tap)]

        async def claim() -> set[str]:
            rows = await pool.fetch("select external_id from claim_events(1000)")
            return {r["external_id"] for r in rows} & set(ids)

        assert await store_events(pool, [ig, fb, tap], 300) == 3
        assert await store_events(pool, [ig], 300) == 0  # Meta's redelivery does not restart the wait
        waits = await pool.fetch("select extract(epoch from next_attempt_at - created_at)::int as s, payload "
                                 "from events where external_id = any($1::text[]) order by id", ids)
        assert [r["s"] for r in waits] == [300, 300, 0]
        assert json.loads(waits[0]["payload"]) == ig.payload
        assert await claim() == {tap.external_id}
        await pool.execute("update events set next_attempt_at = next_attempt_at - interval '301 seconds' "
                           "where external_id = any($1::text[])", ids)
        assert await claim() == {ig.external_id, fb.external_id}
