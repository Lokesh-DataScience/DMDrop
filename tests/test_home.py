# tests/test_home.py — Home tab: which problems it raises, and the page against a real DB.
import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.admin.home import Health, ago, alerts
from app.config import get_settings
from app.main import app
from tests.test_admin import PW, _settings

NOW = datetime(2026, 12, 22, 12, tzinfo=UTC)
DB = os.environ.get("TEST_DATABASE_URL")


def _health(**kw: Any) -> Health:
    base: dict[str, Any] = {"ig_failed": 0, "fb_failed": 0, "token_failed": False, "oldest_pending": None,
                            "last_event": NOW - timedelta(minutes=5), "active_rules": 1}
    return Health(**{**base, **kw})


def test_healthy_bot_has_no_alerts() -> None:
    assert alerts(_health(), NOW) == []
    assert alerts(_health(oldest_pending=NOW - timedelta(minutes=2)), NOW) == []  # just being processed


@pytest.mark.parametrize(("change", "words"), [
    ({"ig_failed": 1}, "1 Instagram event failed"), ({"fb_failed": 3}, "3 Facebook events failed"),
    ({"ig_failed": 1, "token_failed": True}, "token has expired"), ({"active_rules": 0}, "No keyword rule is on"),
    ({"oldest_pending": NOW - timedelta(hours=2)}, "waiting for 2 h"), ({"last_event": None}, "Nothing has arrived"),
    ({"last_event": NOW - timedelta(days=3)}, "for 3 days"),
])
def test_problem_is_raised(change: dict[str, Any], words: str) -> None:
    assert words in alerts(_health(**change), NOW)[0].text


def test_ago() -> None:
    assert [ago(timedelta(minutes=m)) for m in (0, 59, 60, 47 * 60, 48 * 60)] == [
        "1 min", "59 min", "1 h", "47 h", "2 days"]


@pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL")
def test_home_page(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _settings(db=DB)
    monkeypatch.setattr("app.main.get_settings", lambda: s)
    app.dependency_overrides[get_settings] = lambda: s

    async def seed(acct: str) -> None:
        c = await asyncpg.connect(DB)
        rule = await c.fetchval("""insert into rules (account_id, trigger_type, keyword, resource_name, resource_url)
                                   values ($1::uuid, 'comment', 'GUIDE', 'g', 'https://x') returning id""", acct)
        for who, status in (("asha", "delivered"), ("ravi", None)):
            cid = await c.fetchval("insert into contacts (account_id, igsid, username) values ($1::uuid, $2, $2) "
                                   "returning id", acct, who)
            await c.execute("insert into comment_replies (comment_id, contact_id, rule_id) values ($1, $2, $3)",
                            f"{who}-{acct}", cid, rule)
            if status:
                await c.execute("insert into leads (contact_id, rule_id, status) values ($1, $2, $3)",
                                cid, rule, status)
        await c.close()

    async def event(status: str, error: str | None) -> None:
        c = await asyncpg.connect(DB)
        await c.execute("insert into events (external_id, type, payload, status, last_error) "
                        "values ($1, 'comments', '{}', $2, $3)", uuid.uuid4().hex, status, error)
        await c.close()

    try:
        with TestClient(app) as c:
            c.post("/admin/login", data={"password": PW})
            assert "No keyword rule is on" in c.get("/admin").text
            asyncio.run(seed(app.state.deps.account_id))
            page = c.get("/admin").text
            assert "No keyword rule is on" not in page and "Leads delivered" not in page
            assert "@asha" in page and "Got it" in page
            assert "@ravi" in page and "Hasn&#39;t tapped yet" in page
            asyncio.run(event("failed", "graph 400 code=190 subcode=None: expired"))
            page = c.get("/admin").text
            assert "token has expired" in page and "Needs a look" in page
            asyncio.run(event("done", None))  # a later reply worked: the token is fine again
            page = c.get("/admin").text
            assert "token has expired" not in page and "failed in the last 7 days" in page
    finally:
        app.dependency_overrides.clear()
