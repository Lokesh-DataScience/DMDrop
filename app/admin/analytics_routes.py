# app/admin/analytics_routes.py — the Analytics tab: how reels perform, and how the automation performs.
from typing import Any

import asyncpg
from fastapi import APIRouter, Request, Response

from app.admin.routes import Guard, _account, _pool, back, render, templates
from app.analytics import queries, view
from app.analytics.sync import InsightsSource, last_sync, sync

router = APIRouter(prefix="/admin/analytics", include_in_schema=False)
templates.env.filters["compact"] = view.compact
PERIODS = {"7": "7 days", "30": "30 days", "90": "90 days", "365": "1 year"}
VIEWS = {"reels": "Reels", "automation": "Automation"}
NEED_MIGRATION = "One setup step is left: run migrations/0007_analytics.sql in the Supabase SQL Editor."


async def _reels(pool: asyncpg.Pool, acct: str, days: int, sort: str) -> dict[str, Any]:
    since = queries.period_start(days)
    ranked = view.rank(await queries.reels(pool, acct, since), sort)
    followers = await queries.followers(pool, acct, since)
    synced, problem = await last_sync(pool)
    rates = [r["engagement"] for r in ranked if r["engagement"] is not None]
    known_views = [r["views"] for r in ranked if r["views"] is not None]
    return {
        "reels": ranked, "synced": synced, "problem": problem, "takeaways": view.reel_takeaways(ranked),
        "followers": followers[-1][1] if followers else None,
        "gained": followers[-1][1] - followers[0][1] if len(followers) > 1 else None,
        "since_day": followers[0][0] if followers else None,
        "total_views": sum(known_views) if known_views else None,
        "avg_engagement": view.show("engagement", sum(rates) / len(rates) if rates else None),
        "follower_chart": {"labels": [f"{d:%d %b}" for d, _ in followers], "zero": False,
                           "series": [{"name": "Followers", "values": [n for _, n in followers]}]},
    }


async def _automation(pool: asyncpg.Pool, acct: str, days: int) -> dict[str, Any]:
    since = queries.period_start(days)
    daily = await queries.daily_people(pool, acct, since)
    active = next((i for i, d in enumerate(daily) if d["dms"] or d["taps"] or d["delivered"]), len(daily))
    daily = daily[min(active, max(len(daily) - 7, 0)):]  # don't draw months of zeros from before the bot existed
    f = await queries.funnel(pool, acct, since)
    texts = await queries.by_dm_text(pool, acct, since)
    hours = await queries.comment_hours(pool, since)
    steps = [("Got the DM", f["dms"]), ("Tapped the button", f["taps"]), ("Got the resource", f["delivered"])]
    return {
        "funnel": f, "steps": [(name, n, view.share(n, f["dms"])) for name, n in steps],
        "fb_replies": await queries.fb_replies(pool, acct, since), "daily": daily, "texts": texts, "hours": hours,
        "keywords": await queries.by_keyword(pool, acct, since), "share": view.share, "hour_label": view.hour_label,
        "takeaways": view.bot_takeaways(f, texts, hours),
        "daily_chart": {"labels": [f"{d['day']:%d %b}" for d in daily], "zero": True, "series": [
            {"name": name, "values": [d[k] for d in daily]}
            for k, name in (("dms", "Got the DM"), ("taps", "Tapped the button"), ("delivered", "Got the resource"))]},
        "hour_chart": {"labels": [view.hour_label(h) for h in range(24)], "name": "comments", "values": hours},
    }


@router.get("")
async def analytics_page(request: Request, _: Guard) -> Response:
    pool, acct = _pool(request), _account(request)
    q = request.query_params
    tab = q.get("view", "reels") if q.get("view") in VIEWS else "reels"
    days = q.get("days", "30") if q.get("days") in PERIODS else "30"
    sort = q.get("sort", "views") if q.get("sort") in view.SORTS else "views"
    ctx: dict[str, Any] = {"view": tab, "days": days, "sort": sort, "views": VIEWS, "periods": PERIODS,
                           "sorts": view.SORTS, "setup": None, "data": None}
    if pool and acct:
        try:
            ctx["data"] = await (_reels(pool, acct, int(days), sort) if tab == "reels"
                                 else _automation(pool, acct, int(days)))
        except asyncpg.UndefinedTableError:
            ctx["setup"] = NEED_MIGRATION
    return await render(request, "analytics.html", **ctx)


@router.post("/refresh")
async def analytics_refresh(request: Request, _: Guard) -> Response:
    pool = _pool(request)
    src: InsightsSource | None = getattr(request.app.state, "insights", None)
    if pool is None or src is None:
        return back("/admin/analytics", err="Database not connected.")
    try:
        problem = await sync(pool, src)
    except asyncpg.UndefinedTableError:
        return back("/admin/analytics")  # the page itself says which migration to run
    # A problem is stored with the sync and shown on the page, so it isn't repeated here.
    return back("/admin/analytics", msg=None if problem else "Numbers updated.")
