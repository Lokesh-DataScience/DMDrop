# tests/test_analytics.py — Analytics tab: pure helpers always; sync and pages against a real DB.
import asyncio
import json
import os
import uuid
from datetime import UTC, date, datetime
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.analytics import fb_sync, view
from app.analytics.queries import period_start
from app.analytics.sync import (
    InsightsSource,
    is_reel,
    parse_insights,
    parse_time,
    sync,
)
from app.config import get_settings
from app.main import app
from app.meta.errors import PermanentError
from tests.test_admin import PW, _settings

DB = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL")


def _reel(**kw: Any) -> dict[str, Any]:
    return {"caption": "Hook\nmore", "views": 100, "likes": 10, "comments": 5, "saves": 3, "shares": 2,
            "reach": 80, "follows": 0, **kw}


def test_parsing() -> None:
    assert parse_time("2026-12-20T10:00:00+0000") == datetime(2026, 12, 20, 10, tzinfo=UTC)
    assert is_reel({"media_type": "VIDEO", "permalink": "https://www.instagram.com/reel/x/"})
    assert not is_reel({"media_type": "IMAGE", "permalink": "https://www.instagram.com/p/x/"})
    body = {"data": [{"name": "likes", "values": [{"value": 7}]}, {"name": "reach", "total_value": {"value": 0}},
                     {"name": "saved", "values": []}]}
    assert parse_insights(body) == {"likes": 7, "reach": 0}  # missing stays missing, zero stays zero


def test_numbers_and_ranking() -> None:
    assert [view.compact(n) for n in (None, 0, 9999, 12900, 2_000_000)] == ["–", "0", "9,999", "12.9K", "2M"]
    assert [view.hour_label(h) for h in (0, 11, 12, 23)] == ["12 AM", "11 AM", "12 PM", "11 PM"]
    assert view.engagement(_reel()) == 25.0
    assert view.engagement(_reel(saves=None)) is None and view.engagement(_reel(reach=0)) is None
    ranked = view.rank([_reel(views=None), _reel(views=100), _reel(views=300), _reel(views=50)], "views")
    assert [r["views"] for r in ranked] == [300, 100, 50, None]
    assert ranked[0]["versus"] == "3.0× your usual reel" and ranked[0]["width"] == 100
    assert ranked[3]["shown"] == "–" and ranked[3]["versus"] is None
    assert view.rank([_reel(caption="  ")], "likes")[0]["title"] == "Reel without a caption"


def test_takeaways_need_enough_data() -> None:
    f = {"dms": 5, "taps": 1, "delivered": 0}
    assert view.bot_takeaways(f, [], [0] * 24) == []
    out = view.bot_takeaways({"dms": 20, "taps": 18, "delivered": 8}, [], [0] * 23 + [30])
    assert "10 of 18" in out[0] and "between 11 PM and 12 AM" in out[1]


def test_period_starts_at_ist_midnight() -> None:
    assert period_start(7, date(2026, 12, 22)).astimezone(UTC) == datetime(2026, 12, 15, 18, 30, tzinfo=UTC)


class FakeInstagram:
    def __init__(self, denied: bool = False) -> None:
        self.denied = denied

    async def get_account(self, ig_id: str) -> dict[str, Any]:
        return {"followers_count": 1500}

    async def get_media_page(self, ig_id: str, fields: str, after: str | None) -> dict[str, Any]:
        if "caption" in fields and after is None and self.denied:
            raise PermanentError(400, 100, None, "unknown field caption")
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S+0000")
        if after is None:
            return {"data": [{"id": ig_id + "-r1", "caption": "First <b>", "media_type": "VIDEO", "timestamp": now,
                              "permalink": "https://www.instagram.com/reel/1/", "like_count": 4, "comments_count": 2},
                             {"id": "p", "media_type": "IMAGE", "timestamp": now, "permalink": "https://x/p/1/"}],
                    "paging": {"cursors": {"after": "A"}, "next": "https://..."}}
        return {"data": [{"id": ig_id + "-r2", "caption": "Second", "media_type": "VIDEO", "timestamp": now,
                          "permalink": "https://www.instagram.com/reel/2/", "like_count": 9, "comments_count": 1}],
                "paging": {"cursors": {"after": "B"}}}

    async def get_media_insights(self, media_id: str, metrics: tuple[str, ...]) -> dict[str, Any]:
        if self.denied:
            raise PermanentError(400, 10, None, "no permission")
        return {"data": [{"name": n, "values": [{"value": 40 if n != "reach" else 1000}]} for n in metrics]}


@needs_db
def test_sync_and_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _settings(db=DB)
    monkeypatch.setattr("app.main.get_settings", lambda: s)
    app.dependency_overrides[get_settings] = lambda: s
    ig, uid = s.ig_account_id, uuid.uuid4().hex[:8]

    async def seed(acct: str) -> None:
        """Asha commented on reel 1, was nudged, followed and got it. Ravi commented and never tapped."""
        c = await asyncpg.connect(DB)
        rule = await c.fetchval("""insert into rules (account_id, trigger_type, keyword, resource_name, resource_url)
                                   values ($1::uuid, 'comment', 'GUIDE', 'g', 'https://x') returning id""", acct)
        for who in ("asha", "ravi"):
            cid = await c.fetchval("insert into contacts (account_id, igsid, username) values ($1::uuid, $2, $2) "
                                   "returning id", acct, who)
            key = f"{who}-{uid}"
            await c.execute("insert into events (external_id, type, payload) values ($1, 'comments', $2::jsonb)", key,
                            json.dumps({"entry_id": ig, "value": {"id": key, "from": {"id": who},
                                                                  "media": {"id": ig + "-r1"}}}))
            await c.execute("insert into comment_replies (comment_id, contact_id, rule_id, replied_at) "
                            "values ($1, $2, $3, now() - interval '3 minutes')", key, cid, rule)
            if who == "asha":
                await c.execute("""insert into messages_log (contact_id, direction, kind, sent_at) values
                                   ($1, 'in', 'postback', now()), ($1, 'out', 'resource', now())""", cid)
                await c.execute("""insert into leads (contact_id, rule_id, status, delivered_at, last_nudge_at)
                                   values ($1, $2, 'delivered', now(), now() - interval '1 minute')""", cid, rule)
        await c.close()

    async def run_sync(fake: FakeInstagram, acct: str) -> tuple[str | None, list[asyncpg.Record]]:
        pool = await asyncpg.create_pool(DB, min_size=1, max_size=2)
        problem = await sync(pool, InsightsSource(fake, ig, acct))
        rows = await pool.fetch("select * from ig_reels where account_id = $1::uuid order by media_id", acct)
        await pool.close()
        return problem, rows

    try:
        with TestClient(app) as c:
            assert c.get("/admin/analytics", follow_redirects=False).status_code == 303  # needs login
            c.post("/admin/login", data={"password": PW})
            acct = app.state.deps.account_id
            # No insights permission: likes and comments still arrive, the page says what to fix.
            problem, rows = asyncio.run(run_sync(FakeInstagram(denied=True), acct))
            assert problem and "instagram_manage_insights" in problem and "IG_ACCESS_TOKEN" in problem
            assert [(r["likes"], r["views"]) for r in rows] == [(4, None), (9, None)]
            assert "instagram_manage_insights" in c.get("/admin/analytics").text
            problem, rows = asyncio.run(run_sync(FakeInstagram(), acct))
            assert problem is None and [r["views"] for r in rows] == [40, 40]
            # A later failed sync keeps the numbers we have.
            _, rows = asyncio.run(run_sync(FakeInstagram(denied=True), acct))
            assert [r["views"] for r in rows] == [40, 40] and rows[0]["caption"] == "First <b>"

            asyncio.run(seed(acct))
            page = c.get("/admin/analytics?sort=follows").text
            assert page.index("First &lt;b&gt;") < page.index("Second") and "First <b>" not in page
            assert "1,500" in page
            bot = c.get("/admin/analytics?view=automation&days=7").text
            assert "50% of people who got the DM" in bot and "GUIDE" in bot
            chart = json.loads(bot.split("data-line='")[1].split("'")[0])
            assert [line["values"][-1] for line in chart["series"]] == [2, 1, 1] and len(chart["labels"]) == 7
            for q in ("?days=abc&sort=drop&view=x", "?days=365&sort=engagement", "?view=automation&days=365"):
                assert c.get("/admin/analytics" + q).status_code == 200
    finally:
        app.dependency_overrides.clear()


# ---------- Facebook ----------

def test_fb_post_parsing() -> None:
    assert fb_sync.is_own_post({"from": {"id": "P"}}, "P") and fb_sync.is_own_post({}, "P")
    assert not fb_sync.is_own_post({"from": {"id": "visitor"}}, "P")
    assert not fb_sync.is_own_post({"from": {"id": "P"}, "is_published": False}, "P")
    assert fb_sync.total({"reactions": {"summary": {"total_count": 0}}}, "reactions") == 0
    assert fb_sync.total({}, "comments") is None


class FakePage:
    """mode: ok | denied (no read_insights) | retired (post_clicks no longer exists)."""
    def __init__(self, page_id: str, mode: str = "ok") -> None:
        self.page_id, self.mode = page_id, mode

    async def get_account(self, ig_id: str) -> dict[str, Any]:
        return {"followers_count": 820}

    async def get_page_posts(self, page_id: str, fields: str, after: str | None) -> dict[str, Any]:
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S+0000")
        def post(n: int, author: str, **kw: Any) -> dict[str, Any]:
            return {"id": f"{page_id}_{n}", "from": {"id": author}, "created_time": now, "is_published": True,
                    "message": f"Post {n}", "reactions": {"summary": {"total_count": n}},
                    "comments": {"summary": {"total_count": 3}}, **kw}
        return {"data": [post(1, page_id, shares={"count": 2}), post(2, page_id), post(3, "visitor")]}

    async def get_post_insights(self, post_id: str, metrics: tuple[str, ...]) -> dict[str, Any]:
        if self.mode == "denied":
            raise PermanentError(403, 200, None, "read_insights")
        if self.mode == "retired" and "post_clicks" in metrics:
            raise PermanentError(400, 100, None, "invalid metric")
        return {"data": [{"name": m, "values": [{"value": 50}]} for m in metrics]}


@needs_db
def test_facebook_sync_and_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    page_id = uuid.uuid4().hex[:10]
    s = _settings(db=DB).model_copy(update={"fb_page_id": page_id, "fb_page_token": SecretStr("p")})
    monkeypatch.setattr("app.main.get_settings", lambda: s)
    app.dependency_overrides[get_settings] = lambda: s

    async def run_sync(mode: str, acct: str) -> tuple[str | None, list[asyncpg.Record]]:
        pool = await asyncpg.create_pool(DB, min_size=1, max_size=2)
        problem = await fb_sync.sync(pool, fb_sync.PageSource(FakePage(page_id, mode), page_id, acct))
        rows = await pool.fetch("select * from fb_posts where account_id = $1::uuid order by post_id", acct)
        await pool.close()
        return problem, rows

    async def seed(acct: str) -> None:
        """Three comments on post 2: one answered, one refused by Facebook, one from the Page itself."""
        c = await asyncpg.connect(DB)
        rule = await c.fetchval("""insert into rules (account_id, trigger_type, keyword, resource_name, resource_url)
                                   values ($1::uuid, 'fb_comment', 'JOBS', '', '') returning id""", acct)
        for who, reply in (("a", "r1"), ("b", None), (page_id, None)):
            key = f"{who}-{page_id}"
            await c.execute("insert into events (external_id, type, payload) values ($1, 'feed', $2::jsonb)", key,
                            json.dumps({"entry_id": page_id, "value": {
                                "item": "comment", "verb": "add", "comment_id": key, "post_id": f"{page_id}_2",
                                "from": {"id": who}}}))
            if who != page_id:
                await c.execute("insert into comment_replies (comment_id, rule_id, public_reply_id) "
                                "values ($1, $2, $3)", key, rule, reply)
        await c.close()

    try:
        with TestClient(app) as c:
            c.post("/admin/login", data={"password": PW})
            acct = app.state.deps.account_id
            problem, rows = asyncio.run(run_sync("denied", acct))
            assert problem and "read_insights" in problem and "FB_PAGE_TOKEN" in problem
            assert [(r["reactions"], r["shares"], r["views"]) for r in rows] == [(1, 2, None), (2, 0, None)]
            assert "read_insights" in c.get("/admin/analytics?platform=facebook").text
            assert "read_insights" not in c.get("/admin/analytics").text  # Instagram has its own status
            problem, rows = asyncio.run(run_sync("retired", acct))  # a retired metric doesn't lose the others
            assert problem is None and [(r["views"], r["viewers"], r["clicks"]) for r in rows] == [(50, 50, None)] * 2
            asyncio.run(run_sync("ok", acct))
            asyncio.run(seed(acct))
            page = c.get("/admin/analytics?platform=facebook&sort=replies").text
            assert page.index("Post 2") < page.index("Post 1") and "Post 3" not in page and "820" in page
            bot = c.get("/admin/analytics?platform=facebook&view=automation&days=7").text
            chart = json.loads(bot.split("data-line='")[1].split("'")[0])
            assert chart["series"][1]["values"][-1] == 1 and chart["series"][0]["values"][-1] >= 2
            assert "JOBS" in bot
            for q in ("&sort=saves", "&view=automation&days=365", "&sort=engagement"):
                assert c.get("/admin/analytics?platform=facebook" + q).status_code == 200
    finally:
        app.dependency_overrides.clear()


@needs_db
def test_facebook_not_connected(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _settings(db=DB)
    monkeypatch.setattr("app.main.get_settings", lambda: s)
    app.dependency_overrides[get_settings] = lambda: s
    try:
        with TestClient(app) as c:
            c.post("/admin/login", data={"password": PW})
            assert "FB_PAGE_TOKEN" in c.get("/admin/analytics?platform=facebook").text
            r = c.post("/admin/analytics/refresh", data={"platform": "facebook"})
            assert r.url.params.get("err")
    finally:
        app.dependency_overrides.clear()
