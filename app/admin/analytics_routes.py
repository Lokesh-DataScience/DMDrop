# app/admin/analytics_routes.py — the Analytics tab: how posts perform, and how the automation performs,
# for Instagram and for the Facebook Page.
from datetime import date
from typing import Annotated, Any

import asyncpg
from fastapi import APIRouter, Form, Request, Response

from app.admin.routes import Guard, _account, _pool, back, render, templates
from app.analytics import fb_sync, queries, view
from app.analytics.sync import SYNC_KEY, Job, last_sync

router = APIRouter(prefix="/admin/analytics", include_in_schema=False)
templates.env.filters["compact"] = view.compact
PERIODS = {"7": "7 days", "30": "30 days", "90": "90 days", "365": "1 year"}
PLATFORMS = {"instagram": "Instagram", "facebook": "Facebook"}
VIEWS = {"instagram": {"reels": "Reels", "automation": "Automation"},
         "facebook": {"reels": "Posts", "automation": "Automation"}}
SORTS = {"instagram": view.SORTS, "facebook": view.FB_SORTS}
MIGRATION = {"instagram": "0007_analytics.sql", "facebook": "0008_facebook_analytics.sql"}


def _full(n: int | None) -> str:
    return "–" if n is None else f"{n:,}"


def _details(r: dict[str, Any], sorts: dict[str, str], extra: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Every number of one post, for the opened row."""
    return [(label, view.show(k, r[k]) if k == "engagement" else _full(r[k])) for k, label in sorts.items()] + extra


def _posts(ranked: list[dict[str, Any]], followers: list[tuple[date, int]]) -> dict[str, Any]:
    """What the Reels and Posts pages have in common."""
    rates = [r["engagement"] for r in ranked if r["engagement"] is not None]
    known_views = [r["views"] for r in ranked if r["views"] is not None]
    return {
        "reels": ranked, "takeaways": view.reel_takeaways(ranked),
        "followers": followers[-1][1] if followers else None,
        "gained": followers[-1][1] - followers[0][1] if len(followers) > 1 else None,
        "since_day": followers[0][0] if followers else None,
        "total_views": sum(known_views) if known_views else None,
        "avg_engagement": view.show("engagement", sum(rates) / len(rates) if rates else None),
        "follower_chart": {"labels": [f"{d:%d %b}" for d, _ in followers], "zero": False,
                           "series": [{"name": "Followers", "values": [n for _, n in followers]}]},
    }


async def _ig_reels(pool: asyncpg.Pool, acct: str, days: int, sort: str) -> dict[str, Any]:
    since = queries.period_start(days)
    ranked = view.rank(await queries.reels(pool, acct, since), sort)
    for r in ranked:
        watch = "–" if r["avg_watch_ms"] is None else f"{r['avg_watch_ms'] / 1000:.1f} s"
        r["details"] = _details(r, view.SORTS, [
            ("People reached", _full(r["reach"])), ("Average watch time", watch),
            ("DMs sent by the bot", _full(r["dms"])), ("Resources delivered", _full(r["delivered"]))])
    synced, problem = await last_sync(pool, SYNC_KEY)
    return {**_posts(ranked, await queries.followers(pool, acct, since)), "synced": synced, "problem": problem}


async def _fb_posts(pool: asyncpg.Pool, acct: str, days: int, sort: str) -> dict[str, Any]:
    since = queries.period_start(days)
    ranked = view.rank(await queries.fb_posts(pool, acct, since), sort, "post", view.FB_PARTS)
    for r in ranked:
        r["details"] = _details(r, view.FB_SORTS, [("People who viewed it", _full(r["reach"]))])
    synced, problem = await last_sync(pool, fb_sync.SYNC_KEY)
    return {**_posts(ranked, await queries.fb_followers(pool, acct, since)), "synced": synced, "problem": problem,
            "no_views": bool(ranked) and not problem and all(r["views"] is None for r in ranked)}


def _trim(daily: list[dict[str, Any]], keys: tuple[str, ...]) -> list[dict[str, Any]]:
    """Don't draw months of zeros from before the bot existed, but keep at least a week."""
    active = next((i for i, d in enumerate(daily) if any(d[k] for k in keys)), len(daily))
    return daily[min(active, max(len(daily) - 7, 0)):]


def _daily(daily: list[dict[str, Any]], names: dict[str, str]) -> dict[str, Any]:
    return {"daily": daily, "daily_names": names, "daily_chart": {
        "labels": [f"{d['day']:%d %b}" for d in daily], "zero": True,
        "series": [{"name": name, "values": [d[k] for d in daily]} for k, name in names.items()]}}


def _hours(hours: list[int]) -> dict[str, Any]:
    return {"hours": hours, "hour_label": view.hour_label, "hour_chart": {
        "labels": [view.hour_label(h) for h in range(24)], "name": "comments", "values": hours}}


async def _ig_automation(pool: asyncpg.Pool, acct: str, days: int) -> dict[str, Any]:
    since = queries.period_start(days)
    names = {"dms": "Got the DM", "taps": "Tapped the button", "delivered": "Got the resource"}
    f = await queries.funnel(pool, acct, since)
    texts = await queries.by_dm_text(pool, acct, since)
    hours = await queries.comment_hours(pool, since)
    rate = view.share(f["delivered"], f["dms"])
    return {
        "tiles": [("People who got the DM", f["dms"]), ("Tapped the button", f["taps"]),
                  (f"Got the resource · {rate}%" if rate is not None else "Got the resource", f["delivered"]),
                  ("Followed you to get it", f["follows"])],
        "steps": [(name, f[k], view.share(f[k], f["dms"])) for k, name in names.items()],
        "texts": texts, "share": view.share, "keywords": await queries.by_keyword(pool, acct, since),
        "takeaways": view.bot_takeaways(f, texts, hours), **_hours(hours),
        **_daily(_trim(await queries.daily_people(pool, acct, since), tuple(names)), names),
    }


async def _fb_automation(pool: asyncpg.Pool, acct: str, days: int) -> dict[str, Any]:
    since = queries.period_start(days)
    names = {"comments": "Comments received", "replies": "Answered by the bot"}
    daily = await queries.fb_daily(pool, acct, since)
    hours = await queries.comment_hours(pool, since, facebook=True)
    return {
        "tiles": [(name, sum(d[k] for d in daily)) for k, name in names.items()],
        "keywords": await queries.fb_by_keyword(pool, acct, since),
        "takeaways": view.busiest_hour(hours), **_hours(hours), **_daily(_trim(daily, tuple(names)), names),
    }


@router.get("")
async def analytics_page(request: Request, _: Guard) -> Response:
    pool, acct = _pool(request), _account(request)
    q = request.query_params
    platform = q.get("platform", "") if q.get("platform") in PLATFORMS else "instagram"
    tab = q.get("view", "") if q.get("view") in VIEWS[platform] else "reels"
    days = q.get("days", "") if q.get("days") in PERIODS else "30"
    sort = q.get("sort", "") if q.get("sort") in SORTS[platform] else "views"
    connected = platform in getattr(request.app.state, "analytics", {})
    ctx: dict[str, Any] = {"platform": platform, "platforms": PLATFORMS, "view": tab, "views": VIEWS[platform],
                           "days": days, "periods": PERIODS, "sort": sort, "sorts": SORTS[platform],
                           "connected": connected, "setup": None, "data": None}
    if pool and acct and connected:
        try:
            if tab == "reels":
                posts = _ig_reels if platform == "instagram" else _fb_posts
                ctx["data"] = await posts(pool, acct, int(days), sort)
            else:
                automation = _ig_automation if platform == "instagram" else _fb_automation
                ctx["data"] = await automation(pool, acct, int(days))
        except asyncpg.UndefinedTableError:
            ctx["setup"] = f"One setup step is left: run migrations/{MIGRATION[platform]} in the Supabase SQL Editor."
    return await render(request, "analytics.html", **ctx)


@router.post("/refresh")
async def analytics_refresh(request: Request, _: Guard, platform: Annotated[str, Form()] = "instagram") -> Response:
    job: Job | None = getattr(request.app.state, "analytics", {}).get(platform)
    if job is None:
        return back("/admin/analytics", err="This platform isn't connected.")
    url = f"/admin/analytics?platform={platform}"
    try:
        problem = await job.run()
    except asyncpg.UndefinedTableError:
        return back(url)  # the page itself says which migration to run
    # A problem is stored with the sync and shown on the page, so it isn't repeated here.
    return back(url, msg=None if problem else "Numbers updated.")
