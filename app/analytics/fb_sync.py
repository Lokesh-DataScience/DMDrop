# app/analytics/fb_sync.py — copies Facebook Page post and follower numbers into our database.
# Docs: https://developers.facebook.com/docs/graph-api/reference/insights/ (Page Post metrics)
# Facebook has no saves for Page posts, and gives insights only to Pages with 100 or more likes.
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import asyncpg

from app.analytics.sync import (
    MAX_PAGES,
    PERMISSION_CODES,
    Names,
    friendly_error,
    gather_insights,
    parse_insights,
    parse_time,
)
from app.db.settings import set_setting
from app.lib.logging import log
from app.lib.timefmt import now_ist
from app.meta.errors import GraphError, PermanentError

logger = logging.getLogger("analytics")
SYNC_KEY = "analytics_sync_fb"
MAX_POSTS = 60
FACEBOOK = Names("Facebook", "FB_PAGE_TOKEN", "read_insights")
FIELDS = ("id,message,created_time,permalink_url,full_picture,is_published,from,shares,"
          "reactions.limit(0).summary(true),comments.limit(0).summary(true)")
METRICS = ("post_media_view", "post_total_media_view_unique", "post_clicks")


class PageReader(Protocol):
    async def get_account(self, ig_id: str) -> dict[str, Any]: ...

    async def get_page_posts(self, page_id: str, fields: str, after: str | None) -> dict[str, Any]: ...

    async def get_post_insights(self, post_id: str, metrics: tuple[str, ...]) -> dict[str, Any]: ...


@dataclass(frozen=True)
class PageSource:
    reader: PageReader
    page_id: str
    account_id: str  # accounts.id (uuid)


def is_own_post(p: dict[str, Any], page_id: str) -> bool:
    """Pure. The feed also holds drafts and posts visitors wrote on the Page."""
    return p.get("is_published") is not False and str((p.get("from") or {}).get("id") or page_id) == page_id


def total(p: dict[str, Any], edge: str) -> int | None:
    """Pure. Count from an edge summary; missing stays missing."""
    n = ((p.get(edge) or {}).get("summary") or {}).get("total_count")
    return n if isinstance(n, int) else None


async def _list_posts(src: PageSource) -> list[dict[str, Any]]:
    posts: list[dict[str, Any]] = []
    after: str | None = None
    for _ in range(MAX_PAGES):
        page = await src.reader.get_page_posts(src.page_id, FIELDS, after)
        posts += [p for p in page.get("data") or [] if is_own_post(p, src.page_id)]
        paging = page.get("paging") or {}
        after = (paging.get("cursors") or {}).get("after")
        if len(posts) >= MAX_POSTS or not after or not paging.get("next"):
            break
    return posts[:MAX_POSTS]


async def _post_insights(src: PageSource, post_id: str) -> dict[str, int]:
    """Meta retires Facebook metrics often, and one retired name fails the whole request: then ask one by one."""
    try:
        return parse_insights(await src.reader.get_post_insights(post_id, METRICS))
    except PermanentError as err:
        if err.code != 100:
            raise
        out: dict[str, int] = {}
        failed = 0
        for metric in METRICS:
            try:
                out |= parse_insights(await src.reader.get_post_insights(post_id, (metric,)))
            except PermanentError as single:
                if single.code in PERMISSION_CODES:
                    raise
                failed += 1
        if failed == len(METRICS):
            raise
        return out


async def _save_post(pool: asyncpg.Pool, account_id: str, p: dict[str, Any], i: dict[str, int]) -> None:
    # coalesce: a sync that couldn't read a number keeps the last known one.
    await pool.execute(
        """insert into fb_posts (post_id, account_id, message, permalink, picture_url, posted_at,
                                 reactions, comments, shares, views, viewers, clicks)
           values ($1, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
           on conflict (post_id) do update set
             message = excluded.message, permalink = excluded.permalink, picture_url = excluded.picture_url,
             reactions = coalesce(excluded.reactions, fb_posts.reactions),
             comments = coalesce(excluded.comments, fb_posts.comments),
             shares = excluded.shares,
             views = coalesce(excluded.views, fb_posts.views),
             viewers = coalesce(excluded.viewers, fb_posts.viewers),
             clicks = coalesce(excluded.clicks, fb_posts.clicks),
             synced_at = now()""",
        str(p["id"]), account_id, str(p.get("message") or ""), p.get("permalink_url"), p.get("full_picture"),
        parse_time(str(p["created_time"])), total(p, "reactions"), total(p, "comments"),
        (p.get("shares") or {}).get("count", 0),  # Facebook leaves "shares" out when there are none
        i.get("post_media_view"), i.get("post_total_media_view_unique"), i.get("post_clicks"))


async def sync(pool: asyncpg.Pool, src: PageSource) -> str | None:
    """Refresh everything. Returns a readable problem, or None when all went well."""
    problem: str | None = None
    try:
        followers = (await src.reader.get_account(src.page_id)).get("followers_count")
        if isinstance(followers, int):
            await pool.execute(
                """insert into fb_follower_days (account_id, day, followers) values ($1::uuid, $2, $3)
                   on conflict (account_id, day) do update set followers = excluded.followers""",
                src.account_id, now_ist().date(), followers)
        posts = await _list_posts(src)

        async def fetch(post_id: str) -> dict[str, int]:
            return await _post_insights(src, post_id)

        numbers, problem = await gather_insights([str(p["id"]) for p in posts], fetch, FACEBOOK)
        for p, i in zip(posts, numbers, strict=True):
            await _save_post(pool, src.account_id, p, i)
        log(logger, "facebook analytics synced", posts=len(posts), problem=problem)
    except GraphError as err:
        problem = friendly_error(err, FACEBOOK)
        log(logger, "facebook analytics sync failed", logging.WARNING, error=err.message)
    await set_setting(pool, SYNC_KEY, {"at": datetime.now(UTC).isoformat(), "error": problem})
    return problem
