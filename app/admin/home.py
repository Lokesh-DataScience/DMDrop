# app/admin/home.py — what the Home tab shows at first glance: is the bot working, what needs fixing, who came in.
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg

QUIET_AFTER = timedelta(hours=24)
STUCK_AFTER = timedelta(minutes=10)
FAILED_WINDOW = "7 days"
TOKEN_ERROR = f"(status = 'failed' and last_error like '%code=190%' and created_at > now() - interval '{FAILED_WINDOW}')"


@dataclass(frozen=True)
class Alert:
    text: str
    url: str | None = None
    action: str = ""


@dataclass(frozen=True)
class Health:
    ig_failed: int
    fb_failed: int
    token_failed: bool                 # Meta error 190 (bad token), and no reply has worked since
    oldest_pending: datetime | None    # when the most overdue event was due (comments wait on purpose)
    last_event: datetime | None
    active_rules: int


def ago(d: timedelta) -> str:
    """Pure. '5 min', '3 h', '2 days'."""
    minutes = int(d.total_seconds() // 60)
    if minutes < 60:
        return f"{max(minutes, 1)} min"
    if minutes < 48 * 60:
        return f"{minutes // 60} h"
    return f"{minutes // (24 * 60)} days"


def alerts(h: Health, now: datetime) -> list[Alert]:
    """Pure. Most urgent first; empty means all good."""
    out: list[Alert] = []
    if h.token_failed:
        out.append(Alert("A Meta token has expired or is invalid. Make a new one and update it in Render.",
                         "/admin/logs?platform=instagram&status=failed" if h.ig_failed
                         else "/admin/logs?platform=facebook&status=failed", "See errors"))
    for n, platform, label in ((h.ig_failed, "instagram", "Instagram"), (h.fb_failed, "facebook", "Facebook")):
        if n:
            out.append(Alert(f"{n} {label} event{'s' if n > 1 else ''} failed in the last 7 days.",
                             f"/admin/logs?platform={platform}&status=failed", "Check and retry"))
    if h.oldest_pending and now - h.oldest_pending > STUCK_AFTER:
        out.append(Alert(f"Events have been waiting for {ago(now - h.oldest_pending)}. The bot may be stuck: "
                         "restart it in Render.", "/admin/logs?platform=instagram&status=pending", "See waiting"))
    if h.active_rules == 0:
        out.append(Alert("No keyword rule is on, so nobody gets a reply.", "/admin/rules", "Turn on a rule"))
    if h.last_event is None:
        out.append(Alert("Nothing has arrived from Meta yet."))
    elif now - h.last_event > QUIET_AFTER:
        out.append(Alert(f"Nothing has arrived from Meta for {ago(now - h.last_event)}. If people are commenting, "
                         "check for a pending confirmation there.", "https://developers.facebook.com/apps", "Open Meta"))
    return out


async def health(pool: asyncpg.Pool, acct: str | None) -> Health:
    row = await pool.fetchrow(f"""
        select count(*) filter (where status = 'failed' and type <> 'feed'
                                and created_at > now() - interval '{FAILED_WINDOW}') as ig_failed,
               count(*) filter (where status = 'failed' and type = 'feed'
                                and created_at > now() - interval '{FAILED_WINDOW}') as fb_failed,
               coalesce(max(created_at) filter (where {TOKEN_ERROR} and type <> 'feed')
                        > coalesce(max(created_at) filter (where status = 'done' and type in ('comments', 'postback')),
                                   '-infinity'), false)
               or coalesce(max(created_at) filter (where {TOKEN_ERROR} and type = 'feed')
                           > coalesce(max(created_at) filter (where status = 'done' and type = 'feed'), '-infinity'),
                           false) as token_failed,
               min(next_attempt_at) filter (where status = 'pending') as oldest_pending,
               max(created_at) as last_event,
               (select count(*) from rules where active and account_id = $1::uuid) as active_rules
        from events""", acct)
    assert row is not None
    return Health(**dict(row))


async def latest_people(pool: asyncpg.Pool, acct: str | None) -> list[dict[str, Any]]:
    """The last 5 people who commented a keyword on Instagram, and where each one is now."""
    rows = await pool.fetch("""
        select * from (
          select distinct on (c.id) c.id, c.username, c.igsid, r.keyword, cr.replied_at,
                 coalesce(l.status, 'no_tap') as status
          from comment_replies cr
          join contacts c on c.id = cr.contact_id and c.account_id = $1::uuid
          join rules r on r.id = cr.rule_id
          left join leads l on l.contact_id = c.id and l.rule_id = r.id
          order by c.id, cr.replied_at desc) p
        order by replied_at desc limit 5""", acct)
    return [dict(r) for r in rows]


def now_utc() -> datetime:
    return datetime.now(UTC)
