# tests/test_follow_gate.py — the brief's required cases for the follow gate and resource sender.
# Pure checks always run; DB-backed checks run when TEST_DATABASE_URL is set.
import os
import uuid
from typing import Any

import asyncpg
import pytest

from app.db.accounts import ensure_account
from app.db.contacts import touch_window, upsert_contact
from app.db.rules import get_rule
from app.delivery.resource_sender import Recipient, request_resource
from app.gate.follow_gate import check_follow, first_name_of
from app.handlers.postback import handle_postback, parse_postback
from app.meta.errors import PermanentError, TransientError

URL = "https://example.com/the-guide"


class FakeMessenger:
    def __init__(self, profile: dict[str, Any] | Exception, link_ok: bool = True) -> None:
        self.profile, self.link_ok = profile, link_ok
        self.links: list[tuple[str, str] | None] = []
        self.sent: list[tuple[str, str, tuple[str, str] | None]] = []

    async def get_user_profile(self, igsid: str) -> dict[str, Any]:
        if isinstance(self.profile, Exception):
            raise self.profile
        return self.profile

    async def profile_url(self) -> str | None:
        return "https://www.instagram.com/me/"

    async def send_message(self, igsid: str, text: str, button: tuple[str, str] | None = None,
                           link: tuple[str, str] | None = None) -> dict[str, Any]:
        if link and not self.link_ok:
            raise PermanentError(400, 100, None, "bad button")
        self.sent.append((igsid, text, button))
        self.links.append(link)
        return {"message_id": "m"}

    async def send_private_reply(self, comment_id: str, text: str,
                                 button: tuple[str, str] | None = None) -> dict[str, Any]:
        raise AssertionError("not used")

    async def reply_to_comment(self, comment_id: str, text: str) -> dict[str, Any]:
        raise AssertionError("not used")

    def resource_sent(self) -> bool:
        return any(URL in t for _, t, _ in self.sent)


FOLLOWING = {"name": "Asha Rao", "username": "asha", "is_user_follow_business": True}
NOT_FOLLOWING = {"name": "Asha Rao", "username": "asha", "is_user_follow_business": False}


async def test_check_follow_fails_closed() -> None:
    assert (await check_follow(FakeMessenger(FOLLOWING), "u")).following
    assert not (await check_follow(FakeMessenger(NOT_FOLLOWING), "u")).following
    assert not (await check_follow(FakeMessenger({"name": "x"}), "u")).following            # field missing
    assert not (await check_follow(FakeMessenger({"is_user_follow_business": "true"}), "u")).following
    assert not (await check_follow(FakeMessenger(PermanentError(400, 100, None, "consent")), "u")).following
    with pytest.raises(TransientError):  # retried later, never delivered
        await check_follow(FakeMessenger(TransientError(500, None, None, "x")), "u")


def test_first_name_and_postback_parsing() -> None:
    assert first_name_of("Asha Rao") == "Asha"
    assert first_name_of("  ") is None and first_name_of(None) is None
    assert parse_postback({"sender": {"id": "u"}, "postback": {"payload": "SEND_RESOURCE:r1"}}) == (
        "u", "SEND_RESOURCE", "r1")
    assert parse_postback({"sender": {"id": "u"}, "postback": {"payload": "FOLLOW_CHECK:r1"}})[1] == "FOLLOW_CHECK"  # type: ignore[index]
    assert parse_postback({"sender": {"id": "u"}, "postback": {"payload": "OTHER:r1"}}) is None
    assert parse_postback({"postback": {"payload": "SEND_RESOURCE:r1"}}) is None


DB = os.environ.get("TEST_DATABASE_URL")
db = pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL to a scratch Postgres with migrations applied")


async def _setup() -> tuple[asyncpg.Pool, str, str, Recipient]:
    pool = await asyncpg.create_pool(DB, statement_cache_size=0)
    assert pool is not None
    acct = await ensure_account(pool, "own-" + uuid.uuid4().hex[:8])
    rule_id = str(await pool.fetchval(
        """insert into rules (account_id, trigger_type, keyword, resource_name, resource_url)
           values ($1, 'comment', 'guide', 'the guide', $2) returning id""", acct, URL))
    for i in range(3):
        await pool.execute("insert into reply_variants (account_id, pool, body, button_label) "
                           "values ($1, 'nudge', $2, 'I''ve followed')", acct, f"nudge{i} {{first_name}} {{resource}}")
    igsid = "u-" + uuid.uuid4().hex[:8]
    contact = await upsert_contact(pool, acct, igsid, None)
    await touch_window(pool, contact)
    return pool, acct, rule_id, Recipient(contact, igsid)


async def _state(pool: asyncpg.Pool, who: Recipient, rule_id: str) -> tuple[list[str], str, int]:
    tags = await pool.fetchval("select tags from contacts where id = $1", who.contact_id)
    lead = await pool.fetchrow("select status, nudge_count from leads where contact_id = $1 and rule_id = $2::uuid",
                               who.contact_id, rule_id)
    assert lead is not None
    return sorted(tags), lead["status"], lead["nudge_count"]


@db
async def test_following_gets_resource_tagged_and_lead_logged() -> None:
    pool, acct, rid, who = await _setup()
    m = FakeMessenger(FOLLOWING)
    rule = await get_rule(pool, acct, rid)
    assert rule is not None
    assert await request_resource(pool, m, acct, who, rule) == "delivered"
    assert m.resource_sent() and "Asha" in m.sent[0][1]
    assert await _state(pool, who, rid) == (["delivered"], "delivered", 0)
    await pool.close()


@db
async def test_not_following_gets_nudge_never_resource() -> None:
    pool, acct, rid, who = await _setup()
    m = FakeMessenger(NOT_FOLLOWING)
    rule = await get_rule(pool, acct, rid)
    assert rule is not None
    assert await request_resource(pool, m, acct, who, rule) == "nudged"
    assert not m.resource_sent()
    assert m.sent[0][2] is not None and m.sent[0][2][1] == f"FOLLOW_CHECK:{rid}"
    assert await _state(pool, who, rid) == (["awaiting_follow"], "awaiting_follow", 1)
    await pool.close()


@db
async def test_nudge_has_follow_link_and_survives_its_rejection() -> None:
    pool, acct, rid, who = await _setup()
    rule = await get_rule(pool, acct, rid)
    assert rule is not None
    m = FakeMessenger(NOT_FOLLOWING)
    assert await request_resource(pool, m, acct, who, rule) == "nudged"
    assert m.links == [("Follow me", "https://www.instagram.com/me/")]
    m = FakeMessenger(NOT_FOLLOWING, link_ok=False)
    assert await request_resource(pool, m, acct, who, rule) == "nudged"
    assert m.links == [None] and m.sent[0][2] is not None  # sent once, still with the check button
    await pool.close()


@db
async def test_api_error_does_not_deliver() -> None:
    pool, acct, rid, who = await _setup()
    rule = await get_rule(pool, acct, rid)
    assert rule is not None
    m = FakeMessenger(PermanentError(400, 100, None, "consent"))
    assert await request_resource(pool, m, acct, who, rule) == "nudged"
    assert not m.resource_sent()
    m = FakeMessenger(TransientError(500, None, None, "x"))
    with pytest.raises(TransientError):
        await request_resource(pool, m, acct, who, rule)
    assert m.sent == []
    await pool.close()


@db
async def test_third_nudge_is_the_last() -> None:
    pool, acct, rid, who = await _setup()
    m = FakeMessenger(NOT_FOLLOWING)
    rule = await get_rule(pool, acct, rid)
    assert rule is not None
    outcomes = [await request_resource(pool, m, acct, who, rule) for _ in range(5)]
    assert outcomes == ["nudged", "nudged", "nudged", "capped", "capped"]
    assert len(m.sent) == 3 and not m.resource_sent()
    assert len({t for _, t, _ in m.sent}) == 3  # nudge wording rotates
    assert await _state(pool, who, rid) == (["no_follow"], "no_follow", 3)
    # Following later still unlocks it on the next tap.
    m2 = FakeMessenger(FOLLOWING)
    assert await request_resource(pool, m2, acct, who, rule) == "delivered"
    await pool.close()


@db
async def test_outside_window_sends_nothing() -> None:
    pool, acct, rid, who = await _setup()
    await pool.execute("update contacts set last_user_msg_at = now() - interval '25 hours' where id = $1",
                       who.contact_id)
    m = FakeMessenger(FOLLOWING)
    rule = await get_rule(pool, acct, rid)
    assert rule is not None
    assert await request_resource(pool, m, acct, who, rule) == "outside_window"
    assert m.sent == []
    await pool.close()


@db
async def test_postback_flow_end_to_end() -> None:
    pool, acct, rid, who = await _setup()
    m = FakeMessenger(FOLLOWING)
    tap = {"sender": {"id": who.igsid}, "postback": {"mid": "x", "payload": f"SEND_RESOURCE:{rid}"}}
    assert await handle_postback(pool, m, acct, tap) == "done"
    assert m.resource_sent()
    bad = {"sender": {"id": who.igsid}, "postback": {"payload": "SEND_RESOURCE:not-a-uuid"}}
    assert await handle_postback(pool, m, acct, bad) == "ignored"
    await pool.close()


@db
async def test_new_comment_gives_fresh_nudges() -> None:
    from app.db.leads import reset_nudges
    pool, acct, rid, who = await _setup()
    m = FakeMessenger(NOT_FOLLOWING)
    rule = await get_rule(pool, acct, rid)
    assert rule is not None
    for _ in range(4):
        await request_resource(pool, m, acct, who, rule)
    assert await request_resource(pool, m, acct, who, rule) == "capped"
    await reset_nudges(pool, who.contact_id, rid)  # what a new keyword comment does
    assert await request_resource(pool, m, acct, who, rule) == "nudged"
    await pool.close()
