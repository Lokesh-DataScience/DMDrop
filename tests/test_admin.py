# tests/test_admin.py — control panel: auth always; pages against a real DB when TEST_DATABASE_URL is set.
import asyncio
import os
import uuid
from collections.abc import Iterator

import asyncpg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.admin.auth import LoginLimiter, make_session, valid_session
from app.config import Settings, get_settings
from app.main import app

PW = "correct horse battery"


def _settings(pw: str | None = PW, db: str | None = None) -> Settings:
    return Settings(meta_app_secret=SecretStr("s"), verify_token=SecretStr("v"), ig_access_token=SecretStr("x"),
                    ig_account_id="own-" + uuid.uuid4().hex[:6], drain_secret=SecretStr("d"),
                    admin_password=SecretStr(pw) if pw else None,
                    database_url=SecretStr(db) if db else None, run_worker_loop=False,
                    _env_file=None)  # type: ignore[call-arg]


def test_session_tokens() -> None:
    s = _settings()
    tok = make_session(s, now=1000)
    assert valid_session(s, tok, now=2000)
    assert not valid_session(s, tok, now=1000 + 31 * 86400)                       # expired
    assert not valid_session(_settings("another long password"), tok, now=2000)   # password changed
    assert not valid_session(s, tok[:-1] + ("0" if tok[-1] != "0" else "1"), now=2000)
    assert not valid_session(s, None) and not valid_session(s, "junk")


def test_limiter() -> None:
    lim = LoginLimiter()
    for _ in range(5):
        assert not lim.blocked("1.1.1.1", now=100)
        lim.fail("1.1.1.1", now=100)
    assert lim.blocked("1.1.1.1", now=100) and not lim.blocked("2.2.2.2", now=100)
    assert not lim.blocked("1.1.1.1", now=100 + 901)


@pytest.fixture
def client() -> Iterator[TestClient]:
    app.dependency_overrides[get_settings] = _settings
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_panel_needs_login(client: TestClient) -> None:
    r = client.get("/admin", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/login"
    assert client.get("/admin/login").status_code == 200


def test_wrong_then_right_password(client: TestClient) -> None:
    r = client.post("/admin/login", data={"password": "nope"}, follow_redirects=False)
    assert "err=" in r.headers["location"]
    r = client.post("/admin/login", data={"password": PW}, follow_redirects=False)
    assert r.headers["location"] == "/admin" and "adm_session" in r.cookies
    assert client.get("/admin").status_code == 200  # no DB: page still renders with a notice


def test_cross_site_post_blocked(client: TestClient) -> None:
    client.post("/admin/login", data={"password": PW})
    r = client.post("/admin/pause", data={"value": "on"}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403


def test_panel_off_without_password() -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(pw=None)
    try:
        c = TestClient(app)
        assert c.get("/admin/login").status_code == 404
        assert c.get("/admin").status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_static_files_and_traversal(client: TestClient) -> None:
    assert client.get("/admin/static/style.css").status_code == 200
    assert client.get("/admin/manifest.webmanifest").status_code == 200
    assert client.get("/admin/sw.js").headers["service-worker-allowed"] == "/admin/"
    assert client.get("/admin/static/..%2F..%2Fconfig.py").status_code == 404


DB = os.environ.get("TEST_DATABASE_URL")


@pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL")
def test_full_panel_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _settings(db=DB)
    monkeypatch.setattr("app.main.get_settings", lambda: s)
    app.dependency_overrides[get_settings] = lambda: s
    try:
        with TestClient(app) as c:
            c.post("/admin/login", data={"password": PW})
            # rules
            r = c.post("/admin/rules", data={"keyword": "GUIDE", "resource_name": "the guide",
                                             "resource_url": "https://x.example/g", "tags": "Guide lead"})
            assert "added" in str(r.url)
            assert c.post("/admin/rules", data={"keyword": "X", "resource_name": "x",
                                                "resource_url": "ftp://bad"}).url.params.get("err")
            page = c.get("/admin/rules").text
            assert "GUIDE" in page and "guide" in page and "lead" in page
            rule_id = page.split('href="/admin/rules/')[1].split('"')[0]
            assert c.get(f"/admin/rules/{rule_id}").status_code == 200
            c.post(f"/admin/rules/{rule_id}/toggle")
            assert "Off" in c.get("/admin/rules").text
            # replies
            c.post("/admin/replies", data={"pool": "dm", "body": "Hi {first_name}!", "button_label": "Send it",
                                           "rule_id": rule_id})
            assert c.post("/admin/replies", data={"pool": "dm", "body": "x",
                                                  "button_label": "x" * 21}).url.params.get("err")
            assert "Hi {first_name}!" in c.get("/admin/replies?pool=dm").text
            # pause
            c.post("/admin/pause", data={"value": "on"})
            assert "Automation is paused" in c.get("/admin").text
            c.post("/admin/pause", data={"value": "off"})
            # contacts
            acct = app.state.deps.account_id
            async def add_contact() -> str:
                conn = await asyncpg.connect(DB)
                cid = await conn.fetchval("insert into contacts (account_id, igsid, username, tags) "
                                          "values ($1, 'ig1', 'asha', '{commented}') returning id", acct)
                await conn.close()
                return str(cid)
            cid = asyncio.run(add_contact())
            assert "@asha" in c.get("/admin/contacts?tag=commented").text
            c.post(f"/admin/contacts/{cid}/tags", data={"add": "VIP"})
            c.post(f"/admin/contacts/{cid}/fields", data={"key": "email", "value": "a@example.com"})
            page = c.get(f"/admin/contacts/{cid}").text
            assert "vip" in page and "a@example.com" in page
            csv_text = c.get("/admin/contacts.csv?tag=vip").text
            assert "asha" in csv_text and "a@example.com" in csv_text
            c.post(f"/admin/contacts/{cid}/delete")
            assert "@asha" not in c.get("/admin/contacts").text
            assert c.get("/admin/logs").status_code == 200
            async def add_reaction() -> None:
                conn = await asyncpg.connect(DB)
                await conn.execute("""insert into events (external_id, type, payload, status) values
                    ('feed:r1', 'feed', '{"value": {"item": "reaction", "verb": "add"}}', 'ignored'),
                    ('feed:c1', 'feed', '{"value": {"item": "comment", "verb": "add"}}', 'ignored')""")
                await conn.close()
            asyncio.run(add_reaction())
            fb_logs = c.get("/admin/logs?platform=facebook&status=ignored").text
            assert "<b>comment</b>" in fb_logs and "reaction" not in fb_logs
            assert "reaction" not in c.get("/admin").text
            # facebook rule needs only a keyword
            r = c.post("/admin/rules", data={"keyword": "THANKS", "trigger_type": "fb_comment"})
            assert "added" in str(r.url)
            assert "rules?platform=facebook" in str(r.url)
            assert "THANKS" in c.get("/admin/rules?platform=facebook").text
            assert "THANKS" not in c.get("/admin/rules").text  # Instagram tab is the default
            assert c.get("/admin/replies?pool=fb_reply").status_code == 200
            # rule without leads can be deleted
            assert "deleted" in str(c.post(f"/admin/rules/{rule_id}/delete").url)
    finally:
        app.dependency_overrides.clear()


def test_ist_formatting() -> None:
    from datetime import UTC, datetime

    from app.lib.timefmt import fmt_ist
    assert fmt_ist(datetime(2026, 12, 21, 5, 3, tzinfo=UTC)) == "21 Dec 10:33 AM"
    assert fmt_ist(datetime(2026, 12, 21, 9, 0, tzinfo=UTC)) == "21 Dec 02:30 PM"
    assert fmt_ist(datetime(2026, 12, 21, 20, 0, tzinfo=UTC)) == "22 Dec 01:30 AM"  # crosses midnight
    assert fmt_ist(None) == ""
