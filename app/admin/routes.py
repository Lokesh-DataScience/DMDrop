# app/admin/routes.py — mobile control panel at /admin: dashboard, rules, reply texts, contacts, logs.
# Server-rendered HTML forms (POST, then redirect), so it works on any phone browser without a build step.
import csv
import io
import json
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlencode

import asyncpg
from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates

from app.admin import event_view
from app.admin.auth import (
    COOKIE,
    MIN_PASSWORD_LEN,
    SESSION_S,
    LoginLimiter,
    client_ip,
    make_session,
    password_ok,
    same_origin,
    valid_session,
)
from app.config import Settings, get_settings
from app.db.settings import is_paused, set_setting
from app.lib.timefmt import fmt_ist, to_ist
from app.variants.render import BUTTON_MAX_CHARS, TEXT_MAX_BYTES

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))
templates.env.filters["ist"] = fmt_ist
router = APIRouter(prefix="/admin", include_in_schema=False)
limiter = LoginLimiter()
POOLS = ("dm", "public", "nudge", "fb_reply")
TRIGGERS = {"comment": "Instagram", "fb_comment": "Facebook"}
PLATFORMS = {"instagram": "comment", "facebook": "fb_comment"}  # Rules tab: ?platform=
# Facebook Page likes/reactions arrive on the feed webhook too; they are noise in the panel (feed = Facebook Page).
NO_REACTIONS = "coalesce(payload->'value'->>'item', '') <> 'reaction'"
MATCH_MODES = ("word", "contains", "exact")
PAGE = 30


class NeedLogin(Exception):
    pass


class Forbidden(Exception):
    pass


S = Annotated[Settings, Depends(get_settings)]


def guard(request: Request, settings: S) -> None:
    if settings.admin_password is None:
        raise Forbidden
    if not valid_session(settings, request.cookies.get(COOKIE)):
        raise NeedLogin
    if request.method == "POST" and not same_origin(request):
        raise Forbidden


Guard = Annotated[None, Depends(guard)]


def _pool(request: Request) -> asyncpg.Pool | None:
    pool: asyncpg.Pool | None = getattr(request.app.state, "pool", None)
    return pool


def _account(request: Request) -> str | None:
    deps = getattr(request.app.state, "deps", None)
    return deps.account_id if deps else None


def back(url: str, msg: str | None = None, err: str | None = None) -> RedirectResponse:
    q = {k: v for k, v in (("msg", msg), ("err", err)) if v}
    sep = "&" if "?" in url else "?"
    return RedirectResponse(url + (sep + urlencode(q) if q else ""), status_code=303)


async def render(request: Request, name: str, **ctx: Any) -> HTMLResponse:
    pool = _pool(request)
    paused = await is_paused(pool) if pool else False
    return templates.TemplateResponse(request, name, {
        "msg": request.query_params.get("msg"), "err": request.query_params.get("err"),
        "paused": paused, "db": pool is not None, **ctx})


def _fields(raw: Any) -> dict[str, Any]:
    return json.loads(raw) if isinstance(raw, str) else dict(raw or {})


def _tags(raw: str) -> list[str]:
    return sorted({t.strip().lower() for t in raw.replace(",", " ").split() if t.strip()})


# ---------- app shell ----------

@router.get("/manifest.webmanifest")
async def manifest() -> FileResponse:
    return FileResponse(HERE / "static" / "manifest.webmanifest", media_type="application/manifest+json")


@router.get("/sw.js")
async def service_worker() -> FileResponse:
    return FileResponse(HERE / "static" / "sw.js", media_type="text/javascript",
                        headers={"Service-Worker-Allowed": "/admin/", "Cache-Control": "no-cache"})


@router.get("/static/{name}")
async def static(name: str) -> Response:
    path = (HERE / "static" / name).resolve()
    if path.parent != (HERE / "static").resolve() or not path.is_file():
        return Response(status_code=404)
    return FileResponse(path)


# ---------- login ----------

@router.get("/login")
async def login_page(request: Request, settings: S) -> Response:
    if settings.admin_password is None:
        return HTMLResponse("Control panel is off. Set ADMIN_PASSWORD in .env and restart.", status_code=404)
    return templates.TemplateResponse(request, "login.html", {"err": request.query_params.get("err")})


@router.post("/login")
async def login(request: Request, settings: S, password: Annotated[str, Form()] = "") -> Response:
    if settings.admin_password is None:
        return Response(status_code=404)
    if len(settings.admin_password.get_secret_value()) < MIN_PASSWORD_LEN:
        return back("/admin/login", err=f"ADMIN_PASSWORD must be at least {MIN_PASSWORD_LEN} characters.")
    ip = client_ip(request)
    if limiter.blocked(ip):
        return back("/admin/login", err="Too many wrong passwords. Try again in 15 minutes.")
    if not password_ok(settings, password):
        limiter.fail(ip)
        return back("/admin/login", err="Wrong password.")
    resp = back("/admin")
    resp.set_cookie(COOKIE, make_session(settings), max_age=SESSION_S, httponly=True, samesite="lax",
                    secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https",
                    path="/admin")
    return resp


@router.post("/logout")
async def logout(_: Guard) -> Response:
    resp = back("/admin/login")
    resp.delete_cookie(COOKIE, path="/admin")
    return resp


# ---------- dashboard ----------

@router.get("")
async def dashboard(request: Request, _: Guard) -> Response:
    pool = _pool(request)
    if pool is None:
        return await render(request, "dashboard.html", stats=None, events=[])
    stats = await pool.fetchrow("""
        select
          (select count(*) from contacts) as contacts,
          (select count(*) from leads where status = 'delivered') as delivered,
          (select count(*) from leads where status = 'awaiting_follow') as awaiting,
          (select count(*) from leads where status = 'no_follow') as no_follow,
          (select count(*) from messages_log where kind = 'comment' and sent_at > now() - interval '24 hours') as comments_24h,
          (select count(*) from messages_log where kind = 'resource' and sent_at > now() - interval '24 hours') as delivered_24h,
          (select count(*) from events where status = 'pending') as pending,
          (select count(*) from events where status = 'failed') as failed,
          (select count(*) from rules where active) as active_rules,
          (select max(created_at) from events) as last_event""")
    rows = await pool.fetch(f"""select id, type, payload, status, attempts, last_error, created_at from events
                                  where {NO_REACTIONS} order by id desc limit 12""")
    events = [{**dict(r), "payload": (pl := _fields(r["payload"])), "title": _event_title(r["type"], pl),
               "own": event_view.own_activity(r["type"], pl),
               "platform": "Facebook" if r["type"] == "feed" else "Instagram"} for r in rows]
    events = (await _with_replies(pool, events))[:8]
    return await render(request, "dashboard.html", stats=stats, events=events)


@router.post("/pause")
async def pause(request: Request, _: Guard, value: Annotated[str, Form()]) -> Response:
    pool = _pool(request)
    if pool is None:
        return back("/admin", err="Database not connected.")
    await set_setting(pool, "paused", value == "on")
    return back("/admin", msg="Automation paused." if value == "on" else "Automation running.")


# ---------- rules ----------

def _rules_url(trigger: str | None) -> str:
    """The Rules tab for a rule's platform, so you land back where you were."""
    return "/admin/rules?platform=facebook" if trigger == "fb_comment" else "/admin/rules?platform=instagram"


@router.get("/rules")
async def rules_page(request: Request, _: Guard) -> Response:
    pool, acct = _pool(request), _account(request)
    platform = request.query_params.get("platform", "instagram")
    platform = platform if platform in PLATFORMS else "instagram"
    rows = await pool.fetch("""
        select r.*, (select count(*) from leads l where l.rule_id = r.id) as leads,
               (select count(*) from leads l where l.rule_id = r.id and l.status = 'delivered') as delivered
        from rules r where account_id = $1 order by active desc, created_at desc""", acct) if pool else []
    counts = {p: sum(1 for r in rows if r["trigger_type"] == t) for p, t in PLATFORMS.items()}
    trigger = PLATFORMS[platform]
    return await render(request, "rules.html", rules=[r for r in rows if r["trigger_type"] == trigger],
                        platform=platform, trigger=trigger, counts=counts, modes=MATCH_MODES, triggers=TRIGGERS)


def _rule_form(keyword: str, resource_name: str, resource_url: str, match_mode: str,
               trigger: str = "comment") -> str | None:
    if trigger not in TRIGGERS:
        return "Unknown platform."
    if not keyword.strip():
        return "Keyword is required."
    if match_mode not in MATCH_MODES:
        return "Unknown match mode."
    if trigger == "fb_comment":  # Facebook rules only reply publicly; a resource is optional
        if resource_url.strip() and not resource_url.strip().lower().startswith(("https://", "http://")):
            return "Resource link must start with https://"
        return None
    if not resource_name.strip():
        return "Resource name is required."
    if not resource_url.strip().lower().startswith(("https://", "http://")):
        return "Resource link must start with https://"
    return None


@router.post("/rules")
async def rule_create(
    request: Request, _: Guard, keyword: Annotated[str, Form()], resource_name: Annotated[str, Form()] = "",
    resource_url: Annotated[str, Form()] = "", match_mode: Annotated[str, Form()] = "word",
    media_id: Annotated[str, Form()] = "", tags: Annotated[str, Form()] = "", priority: Annotated[int, Form()] = 0,
    trigger_type: Annotated[str, Form()] = "comment",
) -> Response:
    pool, acct = _pool(request), _account(request)
    if pool is None:
        return back(_rules_url(trigger_type), err="Database not connected.")
    if problem := _rule_form(keyword, resource_name, resource_url, match_mode, trigger_type):
        return back(_rules_url(trigger_type), err=problem)
    await pool.execute(
        """insert into rules (account_id, trigger_type, keyword, match_mode, media_id, resource_name,
                              resource_url, tags, priority)
           values ($1, $9, $2, $3, $4, $5, $6, $7, $8)""",
        acct, keyword.strip(), match_mode, media_id.strip() or None, resource_name.strip(), resource_url.strip(),
        _tags(tags), priority, trigger_type)
    return back(_rules_url(trigger_type), msg=f"Rule {keyword.strip()} added.")


@router.get("/rules/{rule_id}")
async def rule_page(request: Request, _: Guard, rule_id: str) -> Response:
    pool, acct = _pool(request), _account(request)
    rule = await _get_rule(pool, acct, rule_id)
    if rule is None:
        return back("/admin/rules", err="Rule not found.")
    return await render(request, "rule_edit.html", rule=rule, modes=MATCH_MODES, triggers=TRIGGERS)


async def _get_rule(pool: asyncpg.Pool | None, acct: str | None, rule_id: str) -> asyncpg.Record | None:
    if pool is None:
        return None
    try:
        return await pool.fetchrow("select * from rules where account_id = $1 and id = $2::uuid", acct, rule_id)
    except asyncpg.DataError:
        return None


@router.post("/rules/{rule_id}")
async def rule_update(
    request: Request, _: Guard, rule_id: str, keyword: Annotated[str, Form()],
    resource_name: Annotated[str, Form()] = "", resource_url: Annotated[str, Form()] = "",
    match_mode: Annotated[str, Form()] = "word", media_id: Annotated[str, Form()] = "",
    tags: Annotated[str, Form()] = "", priority: Annotated[int, Form()] = 0,
) -> Response:
    pool, acct = _pool(request), _account(request)
    existing = await _get_rule(pool, acct, rule_id)
    if existing is None or pool is None:
        return back("/admin/rules", err="Rule not found.")
    if problem := _rule_form(keyword, resource_name, resource_url, match_mode, existing["trigger_type"]):
        return back(f"/admin/rules/{rule_id}", err=problem)
    await pool.execute(
        """update rules set keyword = $3, match_mode = $4, media_id = $5, resource_name = $6, resource_url = $7,
                            tags = $8, priority = $9 where account_id = $1 and id = $2::uuid""",
        acct, rule_id, keyword.strip(), match_mode, media_id.strip() or None, resource_name.strip(),
        resource_url.strip(), list(existing["tags"] or []) if existing["trigger_type"] == "fb_comment" else _tags(tags),
        priority)
    return back(_rules_url(existing["trigger_type"]), msg="Rule saved.")


@router.post("/rules/{rule_id}/toggle")
async def rule_toggle(request: Request, _: Guard, rule_id: str) -> Response:
    pool, acct = _pool(request), _account(request)
    rule = await _get_rule(pool, acct, rule_id)
    if rule is None or pool is None:
        return back("/admin/rules", err="Rule not found.")
    on = await pool.fetchval("update rules set active = not active where account_id = $1 and id = $2::uuid "
                             "returning active", acct, rule_id)
    return back(_rules_url(rule["trigger_type"]), msg="Rule turned on." if on else "Rule turned off.")


@router.post("/rules/{rule_id}/delete")
async def rule_delete(request: Request, _: Guard, rule_id: str) -> Response:
    pool, acct = _pool(request), _account(request)
    rule = await _get_rule(pool, acct, rule_id)
    if rule is None or pool is None:
        return back("/admin/rules", err="Rule not found.")
    n = await pool.fetchval("select count(*) from leads where rule_id = $1::uuid", rule_id)
    if n:
        return back(f"/admin/rules/{rule_id}",
                    err=f"This rule has {n} lead(s), so it can't be deleted. Turn it off instead.")
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("update comment_replies set rule_id = null where rule_id = $1::uuid", rule_id)
        await conn.execute("delete from rules where account_id = $1 and id = $2::uuid", acct, rule_id)
    return back(_rules_url(rule["trigger_type"]), msg="Rule deleted.")


# ---------- reply texts ----------

@router.get("/replies")
async def replies_page(request: Request, _: Guard) -> Response:
    pool, acct = _pool(request), _account(request)
    pool_name = request.query_params.get("pool", "dm")
    pool_name = pool_name if pool_name in POOLS else "dm"
    trigger = "fb_comment" if pool_name == "fb_reply" else "comment"
    rules = await pool.fetch("select id, keyword from rules where account_id = $1 and trigger_type = $2 "
                             "order by keyword", acct, trigger) if pool else []
    rows = await pool.fetch(
        """select v.*, r.keyword from reply_variants v left join rules r on r.id = v.rule_id
           where v.account_id = $1 and v.pool = $2 order by v.rule_id nulls first, v.id""", acct, pool_name) \
        if pool else []
    return await render(request, "replies.html", pool=pool_name, pools=POOLS, variants=rows, rules=rules,
                        max_bytes=TEXT_MAX_BYTES, max_label=BUTTON_MAX_CHARS)


def _variant_form(pool_name: str, body: str, button_label: str) -> str | None:
    if pool_name not in POOLS:
        return "Unknown reply type."
    if not body.strip():
        return "Text is required."
    if len(body.encode()) >= TEXT_MAX_BYTES:
        return f"Text must be under {TEXT_MAX_BYTES} bytes."
    if len(button_label) > BUTTON_MAX_CHARS:
        return f"Button label must be {BUTTON_MAX_CHARS} characters or fewer."
    return None


@router.post("/replies")
async def reply_create(
    request: Request, _: Guard, pool_name: Annotated[str, Form(alias="pool")], body: Annotated[str, Form()],
    button_label: Annotated[str, Form()] = "", rule_id: Annotated[str, Form()] = "",
) -> Response:
    pool, acct = _pool(request), _account(request)
    url = f"/admin/replies?pool={pool_name}"
    if pool is None:
        return back(url, err="Database not connected.")
    if problem := _variant_form(pool_name, body, button_label):
        return back(url, err=problem)
    if rule_id and await _get_rule(pool, acct, rule_id) is None:
        return back(url, err="Rule not found.")
    await pool.execute(
        "insert into reply_variants (account_id, rule_id, pool, body, button_label) values ($1, $2::uuid, $3, $4, $5)",
        acct, rule_id or None, pool_name, body.strip(), button_label.strip() or None)
    return back(url, msg="Reply added.")


async def _variant(pool: asyncpg.Pool | None, acct: str | None, vid: str) -> asyncpg.Record | None:
    if pool is None:
        return None
    try:
        return await pool.fetchrow("select * from reply_variants where account_id = $1 and id = $2::uuid", acct, vid)
    except asyncpg.DataError:
        return None


@router.post("/replies/{vid}")
async def reply_update(
    request: Request, _: Guard, vid: str, body: Annotated[str, Form()],
    button_label: Annotated[str, Form()] = "",
) -> Response:
    pool, acct = _pool(request), _account(request)
    v = await _variant(pool, acct, vid)
    if v is None or pool is None:
        return back("/admin/replies", err="Reply not found.")
    url = f"/admin/replies?pool={v['pool']}"
    if problem := _variant_form(v["pool"], body, button_label):
        return back(url, err=problem)
    await pool.execute("update reply_variants set body = $2, button_label = $3 where id = $1::uuid",
                       vid, body.strip(), button_label.strip() or None)
    return back(url, msg="Reply saved.")


@router.post("/replies/{vid}/toggle")
async def reply_toggle(request: Request, _: Guard, vid: str) -> Response:
    pool, acct = _pool(request), _account(request)
    v = await _variant(pool, acct, vid)
    if v is None or pool is None:
        return back("/admin/replies", err="Reply not found.")
    await pool.execute("update reply_variants set active = not active where id = $1::uuid", vid)
    return back(f"/admin/replies?pool={v['pool']}", msg="Reply updated.")


@router.post("/replies/{vid}/delete")
async def reply_delete(request: Request, _: Guard, vid: str) -> Response:
    pool, acct = _pool(request), _account(request)
    v = await _variant(pool, acct, vid)
    if v is None or pool is None:
        return back("/admin/replies", err="Reply not found.")
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("update messages_log set variant_id = null where variant_id = $1::uuid", vid)
        await conn.execute("delete from reply_variants where id = $1::uuid", vid)
    return back(f"/admin/replies?pool={v['pool']}", msg="Reply deleted.")


# ---------- contacts ----------

def _contact_filter(acct: str | None, q: str, tag: str) -> tuple[str, list[Any]]:
    sql, args = " from contacts c where c.account_id = $1", [acct]
    if q:
        args.append(f"%{q.lstrip('@')}%")
        sql += f" and (c.username ilike ${len(args)} or c.igsid ilike ${len(args)} or c.first_name ilike ${len(args)})"
    if tag:
        args.append(tag)
        sql += f" and ${len(args)} = any(c.tags)"
    return sql, args


@router.get("/contacts")
async def contacts_page(request: Request, _: Guard) -> Response:
    pool, acct = _pool(request), _account(request)
    q, tag = request.query_params.get("q", "").strip(), request.query_params.get("tag", "").strip()
    page = max(int(request.query_params.get("page", "1") or 1), 1)
    rows, total, all_tags = [], 0, []
    if pool:
        where, args = _contact_filter(acct, q, tag)
        total = await pool.fetchval("select count(*)" + where, *args)
        rows = await pool.fetch(
            "select c.id, c.username, c.igsid, c.first_name, c.tags, c.created_at" + where
            + f" order by c.created_at desc limit {PAGE} offset {(page - 1) * PAGE}", *args)
        all_tags = [r["t"] for r in await pool.fetch(
            "select distinct unnest(tags) as t from contacts where account_id = $1 order by 1", acct)]
    qs = urlencode({k: v for k, v in (("q", q), ("tag", tag)) if v})
    return await render(request, "contacts.html", contacts=rows, total=total, q=q, tag=tag, page=page,
                        pages=max((total + PAGE - 1) // PAGE, 1), all_tags=all_tags, qs=qs)


@router.get("/contacts.csv")
async def contacts_csv(request: Request, _: Guard) -> Response:
    pool, acct = _pool(request), _account(request)
    if pool is None:
        return back("/admin/contacts", err="Database not connected.")
    where, args = _contact_filter(acct, request.query_params.get("q", "").strip(),
                                  request.query_params.get("tag", "").strip())
    rows = await pool.fetch("select c.*" + where + " order by c.created_at desc", *args)
    keys = sorted({k for r in rows for k in _fields(r["fields"])})
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["username", "igsid", "first_name", "tags", "is_following", "created_at_ist", *keys])
    for r in rows:
        f = _fields(r["fields"])
        w.writerow([r["username"], r["igsid"], r["first_name"], " ".join(r["tags"]), r["is_following"],
                    to_ist(r["created_at"]).isoformat(timespec="seconds"),  # type: ignore[union-attr]
                    *[f.get(k, "") for k in keys]])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=contacts.csv"})


async def _contact(pool: asyncpg.Pool | None, acct: str | None, cid: str) -> asyncpg.Record | None:
    if pool is None:
        return None
    try:
        return await pool.fetchrow("select * from contacts where account_id = $1 and id = $2::uuid", acct, cid)
    except asyncpg.DataError:
        return None


@router.get("/contacts/{cid}")
async def contact_page(request: Request, _: Guard, cid: str) -> Response:
    pool, acct = _pool(request), _account(request)
    c = await _contact(pool, acct, cid)
    if c is None or pool is None:
        return back("/admin/contacts", err="Contact not found.")
    leads = await pool.fetch("""select l.*, r.keyword, r.resource_name from leads l join rules r on r.id = l.rule_id
                                where l.contact_id = $1 order by l.created_at desc""", c["id"])
    messages = await pool.fetch("""select direction, kind, body, sent_at from messages_log where contact_id = $1
                                   order by id desc limit 40""", c["id"])
    return await render(request, "contact.html", c=c, fields=_fields(c["fields"]), leads=leads, messages=messages)


@router.post("/contacts/{cid}/tags")
async def contact_tags(request: Request, _: Guard, cid: str, add: Annotated[str, Form()] = "",
                       remove: Annotated[str, Form()] = "") -> Response:
    pool, acct = _pool(request), _account(request)
    if await _contact(pool, acct, cid) is None or pool is None:
        return back("/admin/contacts", err="Contact not found.")
    await pool.execute(
        """update contacts set tags = array(select distinct t from unnest(array_cat(tags, $2::text[])) t
           where t <> all($3::text[])) where id = $1::uuid""", cid, _tags(add), _tags(remove))
    return back(f"/admin/contacts/{cid}", msg="Tags updated.")


@router.post("/contacts/{cid}/fields")
async def contact_fields(request: Request, _: Guard, cid: str, key: Annotated[str, Form()],
                         value: Annotated[str, Form()] = "") -> Response:
    pool, acct = _pool(request), _account(request)
    if await _contact(pool, acct, cid) is None or pool is None:
        return back("/admin/contacts", err="Contact not found.")
    key = key.strip()
    if not key:
        return back(f"/admin/contacts/{cid}", err="Field name is required.")
    if value.strip():
        await pool.execute("update contacts set fields = fields || $2::jsonb where id = $1::uuid",
                           cid, json.dumps({key: value.strip()}))
    else:
        await pool.execute("update contacts set fields = fields - $2 where id = $1::uuid", cid, key)
    return back(f"/admin/contacts/{cid}", msg="Field saved." if value.strip() else "Field removed.")


@router.post("/contacts/{cid}/reset")
async def contact_reset(request: Request, _: Guard, cid: str) -> Response:
    pool, acct = _pool(request), _account(request)
    if await _contact(pool, acct, cid) is None or pool is None:
        return back("/admin/contacts", err="Contact not found.")
    await pool.execute("delete from leads where contact_id = $1::uuid", cid)
    await pool.execute("update contacts set tags = '{}', is_following = null where id = $1::uuid", cid)
    return back(f"/admin/contacts/{cid}", msg="Reset: leads, nudges and tags cleared.")


@router.post("/contacts/{cid}/delete")
async def contact_delete(request: Request, _: Guard, cid: str) -> Response:
    pool, acct = _pool(request), _account(request)
    if await _contact(pool, acct, cid) is None or pool is None:
        return back("/admin/contacts", err="Contact not found.")
    await pool.execute("delete from contacts where id = $1::uuid", cid)
    return back("/admin/contacts", msg="Contact and their history deleted.")


# ---------- logs ----------

async def _with_replies(pool: asyncpg.Pool | None, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fold our reply into the user's comment entry, so one comment = one log entry."""
    keys = [k for e in events if (k := event_view.comment_key(e["type"], e["payload"]))]
    rows = await pool.fetch("select comment_id, replied_at, public_reply_id from comment_replies "
                            "where comment_id = any($1::text[])", keys) if keys and pool else []
    return event_view.merge_replies(events, {r["comment_id"]: dict(r) for r in rows})


def _event_title(etype: str, payload: dict[str, Any]) -> str:
    """Heading for a log card: the item (comment, reaction, post...) when Meta sends one, else the field."""
    value = payload.get("value")
    item = value.get("item") if isinstance(value, dict) else None
    return str(item) if item else etype


@router.get("/logs")
async def logs_page(request: Request, _: Guard) -> Response:
    pool = _pool(request)
    status = request.query_params.get("status", "")
    platform = request.query_params.get("platform", "instagram")
    platform = platform if platform in PLATFORMS else "instagram"
    rows: list[asyncpg.Record] = []
    if pool:
        where = f"type = 'feed' and {NO_REACTIONS}" if platform == "facebook" else "type <> 'feed'"
        if status in ("pending", "processing", "done", "failed", "ignored"):
            rows = await pool.fetch(f"select * from events where {where} and status = $1 order by id desc limit 60",
                                    status)
        else:
            status = ""
            rows = await pool.fetch(f"select * from events where {where} order by id desc limit 60")
    events = []
    for r in rows:
        payload = _fields(r["payload"])
        events.append({**dict(r), "payload": payload, "title": _event_title(r["type"], payload),
                       "own": event_view.own_activity(r["type"], payload),
                       "platform": "Facebook" if r["type"] == "feed" else "Instagram",
                       "summary": event_view.summary(r["type"], payload),
                       "details": event_view.details(payload),
                       "payload_pretty": json.dumps(payload, indent=2, ensure_ascii=False)})
    events = await _with_replies(pool, events)
    return await render(request, "logs.html", events=events, status=status, platform=platform)


@router.post("/events/{eid}/retry")
async def event_retry(request: Request, _: Guard, eid: int) -> Response:
    pool = _pool(request)
    if pool is None:
        return back("/admin/logs", err="Database not connected.")
    await pool.execute("""update events set status = 'pending', attempts = 0, next_attempt_at = now(),
                          last_error = null where id = $1 and status = 'failed'""", eid)
    etype = await pool.fetchval("select type from events where id = $1", eid)
    plat = "facebook" if etype == "feed" else "instagram"
    return back(f"/admin/logs?platform={plat}&status=failed", msg="Queued for retry.")
