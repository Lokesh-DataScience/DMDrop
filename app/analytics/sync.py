# app/analytics/sync.py — copies reel and follower numbers from Instagram into our database.
# Runs every few hours in the background and when "Refresh" is tapped in the Analytics tab.
# Docs: https://developers.facebook.com/documentation/instagram-platform/reference/instagram-media/insights
# Instagram does not report followers gained per reel, only for the whole account.
import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import asyncpg

from app.db.settings import get_setting, set_setting
from app.lib.logging import log
from app.lib.timefmt import now_ist
from app.meta.errors import GraphError, PermanentError, RateLimited, TokenError

logger = logging.getLogger("analytics")
SYNC_KEY = "analytics_sync"
SYNC_EVERY = timedelta(hours=6)
MAX_REELS = 60
MAX_PAGES = 5
PARALLEL = 5
METRICS = ("likes", "comments", "saved", "shares", "views", "reach", "ig_reels_avg_watch_time")
FIELDS = "id,caption,media_type,permalink,thumbnail_url,timestamp,like_count,comments_count"
FIELDS_MIN = "id,media_type,permalink,timestamp,like_count,comments_count"
PERMISSION_CODES = {10, *range(200, 300)}


class InsightsReader(Protocol):
    async def get_account(self, ig_id: str) -> dict[str, Any]: ...

    async def get_media_page(self, ig_id: str, fields: str, after: str | None) -> dict[str, Any]: ...

    async def get_media_insights(self, media_id: str, metrics: tuple[str, ...]) -> dict[str, Any]: ...


@dataclass(frozen=True)
class InsightsSource:
    reader: InsightsReader
    ig_id: str
    account_id: str  # accounts.id (uuid)


def is_reel(m: dict[str, Any]) -> bool:
    """Pure. media_product_type is not available on every login type, the permalink is."""
    return m.get("media_type") == "VIDEO" and "/reel/" in str(m.get("permalink") or "")


def parse_time(raw: str) -> datetime:
    """Pure. '2026-12-20T10:00:00+0000' -> aware datetime."""
    return datetime.fromisoformat(raw).astimezone(UTC)


def parse_insights(body: dict[str, Any]) -> dict[str, int]:
    """Pure. {metric: value}. A metric Instagram left out stays missing: missing is not zero."""
    out: dict[str, int] = {}
    for m in body.get("data") or []:
        value = (m.get("total_value") or {}).get("value")
        if value is None:
            values = m.get("values") or []
            value = values[0].get("value") if values else None
        if isinstance(value, (int, float)):
            out[str(m.get("name"))] = round(value)
    return out


@dataclass(frozen=True)
class Names:
    """Words for error messages: which platform, and which setting and permission to fix."""
    platform: str
    token: str
    permission: str


INSTAGRAM = Names("Instagram", "IG_ACCESS_TOKEN", "instagram_manage_insights")


def friendly_error(err: GraphError, names: Names) -> str:
    if isinstance(err, TokenError):
        return f"The {names.platform} token has expired or is invalid. Update {names.token}."
    if isinstance(err, RateLimited):
        return f"{names.platform}'s request limit was reached. The numbers will update later."
    if err.code in PERMISSION_CODES:
        return (f"{names.platform} refused the insights. The token needs the {names.permission} permission: generate "
                f"a new token with it ticked, plus the permissions it has now, and update {names.token}.")
    return f"{names.platform} returned an error: {err.message or err.status}"


async def _list_reels(src: InsightsSource) -> list[dict[str, Any]]:
    reels: list[dict[str, Any]] = []
    after: str | None = None
    fields = FIELDS
    for _ in range(MAX_PAGES):
        try:
            page = await src.reader.get_media_page(src.ig_id, fields, after)
        except PermanentError as err:
            if err.code in PERMISSION_CODES or fields == FIELDS_MIN:
                raise
            fields = FIELDS_MIN  # some login types reject caption/thumbnail: go on without them
            page = await src.reader.get_media_page(src.ig_id, fields, after)
        reels += [m for m in page.get("data") or [] if is_reel(m)]
        paging = page.get("paging") or {}
        after = (paging.get("cursors") or {}).get("after")
        if len(reels) >= MAX_REELS or not after or not paging.get("next"):
            break
    return reels[:MAX_REELS]


async def gather_insights(ids: list[str], fetch: Callable[[str], Awaitable[dict[str, int]]],
                          names: Names) -> tuple[list[dict[str, int]], str | None]:
    """Insights per post, in order. One bad post is skipped; its error is only shown if every post failed."""
    gate = asyncio.Semaphore(PARALLEL)
    errors: list[GraphError] = []

    def blocking() -> list[GraphError]:  # errors every other post would hit too
        return [e for e in errors if isinstance(e, (TokenError, RateLimited)) or e.code in PERMISSION_CODES]

    async def one(post_id: str) -> dict[str, int]:
        async with gate:
            if blocking():
                return {}
            try:
                return await fetch(post_id)
            except GraphError as err:
                errors.append(err)
                return {}

    results = list(await asyncio.gather(*(one(i) for i in ids)))
    if blocking():
        return results, friendly_error(blocking()[0], names)
    return results, friendly_error(errors[0], names) if errors and not any(results) else None


async def _save_reel(pool: asyncpg.Pool, account_id: str, m: dict[str, Any], i: dict[str, int]) -> None:
    # coalesce: a sync that couldn't read a number keeps the last known one.
    await pool.execute(
        """insert into ig_reels (media_id, account_id, caption, permalink, thumbnail_url, posted_at,
                                 likes, comments, saves, shares, views, reach, avg_watch_ms)
           values ($1, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
           on conflict (media_id) do update set
             caption = case when excluded.caption = '' then ig_reels.caption else excluded.caption end,
             permalink = excluded.permalink,
             thumbnail_url = coalesce(excluded.thumbnail_url, ig_reels.thumbnail_url),
             likes = coalesce(excluded.likes, ig_reels.likes),
             comments = coalesce(excluded.comments, ig_reels.comments),
             saves = coalesce(excluded.saves, ig_reels.saves),
             shares = coalesce(excluded.shares, ig_reels.shares),
             views = coalesce(excluded.views, ig_reels.views),
             reach = coalesce(excluded.reach, ig_reels.reach),
             avg_watch_ms = coalesce(excluded.avg_watch_ms, ig_reels.avg_watch_ms),
             synced_at = now()""",
        str(m["id"]), account_id, str(m.get("caption") or ""), m.get("permalink"), m.get("thumbnail_url"),
        parse_time(str(m["timestamp"])), i.get("likes", m.get("like_count")),
        i.get("comments", m.get("comments_count")), i.get("saved"), i.get("shares"), i.get("views"),
        i.get("reach"), i.get("ig_reels_avg_watch_time"))


async def sync(pool: asyncpg.Pool, src: InsightsSource) -> str | None:
    """Refresh everything. Returns a readable problem, or None when all went well."""
    problem: str | None = None
    try:
        followers = (await src.reader.get_account(src.ig_id)).get("followers_count")
        if isinstance(followers, int):
            await pool.execute(
                """insert into follower_days (account_id, day, followers) values ($1::uuid, $2, $3)
                   on conflict (account_id, day) do update set followers = excluded.followers""",
                src.account_id, now_ist().date(), followers)
        reels = await _list_reels(src)

        async def fetch(media_id: str) -> dict[str, int]:
            return parse_insights(await src.reader.get_media_insights(media_id, METRICS))

        numbers, problem = await gather_insights([str(m["id"]) for m in reels], fetch, INSTAGRAM)
        for m, i in zip(reels, numbers, strict=True):
            await _save_reel(pool, src.account_id, m, i)
        log(logger, "analytics synced", reels=len(reels), problem=problem)
    except GraphError as err:
        problem = friendly_error(err, INSTAGRAM)
        log(logger, "analytics sync failed", logging.WARNING, error=err.message)
    await set_setting(pool, SYNC_KEY, {"at": datetime.now(UTC).isoformat(), "error": problem})
    return problem


async def last_sync(pool: asyncpg.Pool, key: str = SYNC_KEY) -> tuple[datetime | None, str | None]:
    raw = await get_setting(pool, key) or {}
    return (datetime.fromisoformat(raw["at"]) if raw.get("at") else None), raw.get("error")


@dataclass(frozen=True)
class Job:
    key: str  # where the result is stored in app_settings
    run: Callable[[], Awaitable[str | None]]


async def run_forever(pool: asyncpg.Pool, jobs: list[Job], check_s: float = 900) -> None:
    """Run each job when its last sync is over 6 hours old. Never stops because of an error."""
    while True:
        for job in jobs:
            try:
                at, _ = await last_sync(pool, job.key)
                if at is None or datetime.now(UTC) - at > SYNC_EVERY:
                    await job.run()
            except asyncpg.UndefinedTableError:
                log(logger, "analytics tables missing: run the newest file in migrations/", logging.WARNING,
                    job=job.key)
            except Exception as exc:  # noqa: BLE001 - analytics must never take the bot down
                log(logger, "analytics loop error", logging.ERROR, job=job.key, error=repr(exc)[:200])
        await asyncio.sleep(check_s)
