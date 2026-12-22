# app/analytics/queries.py — reads for the Analytics tab. Days and hours are IST.
# "DM sent" = a row in comment_replies: exactly one per answered keyword comment, unlike messages_log,
# which can hold a second copy when an event was retried.
from datetime import date, datetime, timedelta
from typing import Any

import asyncpg

from app.lib.timefmt import IST, now_ist

TZ = "'Asia/Kolkata'"
FB_COMMENT = "(type = 'feed' and payload->'value'->>'item' = 'comment' and payload->'value'->>'verb' = 'add')"


def period_start(days: int, today: date | None = None) -> datetime:
    """Midnight IST at the start of a `days`-day period that ends today."""
    first = (today or now_ist().date()) - timedelta(days=days - 1)
    return datetime(first.year, first.month, first.day, tzinfo=IST)


async def reels(pool: asyncpg.Pool, acct: str, since: datetime) -> list[dict[str, Any]]:
    """Reels posted in the period, with what the bot did on each. A lead counts for the reel of the
    person's last keyword comment before it was delivered."""
    rows = await pool.fetch("""
        with replied as (
          select cr.contact_id, cr.rule_id, cr.replied_at, e.payload->'value'->'media'->>'id' as media_id
          from comment_replies cr
          join rules r on r.id = cr.rule_id and r.account_id = $1::uuid and r.trigger_type = 'comment'
          join events e on e.type = 'comments' and e.payload->'value'->>'id' = cr.comment_id
        ), dms as (select media_id, count(*) as n from replied group by 1
        ), won as (
          select distinct on (l.id) l.id, p.media_id, l.last_nudge_at < l.delivered_at as followed
          from leads l join replied p on p.contact_id = l.contact_id and p.rule_id = l.rule_id
                                     and p.replied_at <= l.delivered_at
          where l.status = 'delivered' order by l.id, p.replied_at desc
        ), leads_by as (select media_id, count(*) as n, count(*) filter (where followed) as follows
                        from won group by 1)
        select m.*, coalesce(d.n, 0) as dms, coalesce(w.n, 0) as delivered, coalesce(w.follows, 0) as follows
        from ig_reels m left join dms d using (media_id) left join leads_by w using (media_id)
        where m.account_id = $1::uuid and m.posted_at >= $2 order by m.posted_at desc""", acct, since)
    return [dict(r) for r in rows]


async def followers(pool: asyncpg.Pool, acct: str, since: datetime) -> list[tuple[date, int]]:
    rows = await pool.fetch("select day, followers from follower_days where account_id = $1::uuid and day >= $2 "
                            "order by day", acct, since.date())
    return [(r["day"], r["followers"]) for r in rows]


async def daily_people(pool: asyncpg.Pool, acct: str, since: datetime) -> list[dict[str, Any]]:
    """People per day who got a DM, tapped the button, and received the resource. Quiet days are zeros."""
    rows = await pool.fetch(f"""
        with days as (select generate_series(($2::timestamptz at time zone {TZ})::date,
                                             (now() at time zone {TZ})::date, interval '1 day')::date as day),
        acts as (
          select (cr.replied_at at time zone {TZ})::date as day, 'dms' as kind, cr.contact_id
          from comment_replies cr join rules r on r.id = cr.rule_id
          where r.account_id = $1::uuid and r.trigger_type = 'comment' and cr.replied_at >= $2
          union all
          select (m.sent_at at time zone {TZ})::date, case m.kind when 'postback' then 'taps' else 'delivered' end,
                 m.contact_id
          from messages_log m join contacts c on c.id = m.contact_id
          where c.account_id = $1::uuid and m.kind in ('postback', 'resource') and m.sent_at >= $2)
        select d.day, count(distinct a.contact_id) filter (where a.kind = 'dms') as dms,
               count(distinct a.contact_id) filter (where a.kind = 'taps') as taps,
               count(distinct a.contact_id) filter (where a.kind = 'delivered') as delivered
        from days d left join acts a using (day) group by d.day order by d.day""", acct, since)
    return [dict(r) for r in rows]


async def funnel(pool: asyncpg.Pool, acct: str, since: datetime) -> dict[str, int]:
    """Follows the people first DMed in the period: how many of them tapped, and how many got the resource."""
    row = await pool.fetchrow("""
        with p as (
          select cr.contact_id, min(cr.replied_at) as at from comment_replies cr
          join rules r on r.id = cr.rule_id and r.account_id = $1::uuid and r.trigger_type = 'comment'
          where cr.replied_at >= $2 and cr.contact_id is not null group by 1
        ), s as (
          select exists (select 1 from messages_log m where m.contact_id = p.contact_id and m.kind = 'postback'
                         and m.sent_at >= p.at) as tapped,
                 exists (select 1 from messages_log m where m.contact_id = p.contact_id and m.kind = 'resource'
                         and m.sent_at >= p.at) as delivered,
                 exists (select 1 from leads l where l.contact_id = p.contact_id and l.delivered_at >= p.at
                         and l.last_nudge_at < l.delivered_at) as followed
          from p)
        select count(*) as dms, count(*) filter (where tapped) as taps,
               count(*) filter (where delivered) as delivered, count(*) filter (where followed) as follows
        from s""", acct, since)
    assert row is not None
    return dict(row)


async def by_keyword(pool: asyncpg.Pool, acct: str, since: datetime) -> list[dict[str, Any]]:
    rows = await pool.fetch("""
        with p as (select cr.rule_id, cr.contact_id, min(cr.replied_at) as at from comment_replies cr
                   where cr.replied_at >= $2 and cr.contact_id is not null group by 1, 2)
        select r.keyword, count(*) as dms, count(l.id) as delivered
        from p join rules r on r.id = p.rule_id and r.account_id = $1::uuid and r.trigger_type = 'comment'
        left join leads l on l.contact_id = p.contact_id and l.rule_id = p.rule_id and l.delivered_at >= p.at
        group by r.id, r.keyword order by dms desc, r.keyword limit 10""", acct, since)
    return [dict(r) for r in rows]


async def by_dm_text(pool: asyncpg.Pool, acct: str, since: datetime) -> list[dict[str, Any]]:
    """Per DM text: how many times it was sent and how often the person tapped before their next DM."""
    rows = await pool.fetch("""
        with sent as (
          select m.contact_id, m.variant_id, m.sent_at,
                 lead(m.sent_at) over (partition by m.contact_id order by m.id) as next_at
          from messages_log m join contacts c on c.id = m.contact_id and c.account_id = $1::uuid
          where m.kind = 'private_reply' and m.sent_at >= $2)
        select v.body, count(*) as sent, count(*) filter (where exists (
                 select 1 from messages_log t where t.contact_id = s.contact_id and t.kind = 'postback'
                 and t.sent_at >= s.sent_at and (s.next_at is null or t.sent_at < s.next_at))) as taps
        from sent s join reply_variants v on v.id = s.variant_id
        group by v.id, v.body order by count(*) desc limit 10""", acct, since)
    return [dict(r) for r in rows]


async def comment_hours(pool: asyncpg.Pool, since: datetime, facebook: bool = False) -> list[int]:
    """All comments from other people (keyword or not) by hour of the day, 0-23 IST."""
    kind = FB_COMMENT if facebook else "type = 'comments'"
    rows = await pool.fetch(f"""
        select extract(hour from created_at at time zone {TZ})::int as h, count(*) as n from events
        where {kind} and created_at >= $1
          and payload->'value'->'from'->>'id' is distinct from payload->>'entry_id'
        group by 1""", since)
    found = {r["h"]: r["n"] for r in rows}
    return [found.get(h, 0) for h in range(24)]


# ---------- Facebook Page ----------
# "Answered" needs public_reply_id: a comment Facebook refused to let us answer also has a comment_replies row.

async def fb_posts(pool: asyncpg.Pool, acct: str, since: datetime) -> list[dict[str, Any]]:
    """Page posts from the period, named like reels: likes = all reactions, reach = people who viewed it."""
    rows = await pool.fetch("""
        with answered as (
          select e.payload->'value'->>'post_id' as post_id, count(distinct cr.comment_id) as n
          from comment_replies cr
          join rules r on r.id = cr.rule_id and r.account_id = $1::uuid and r.trigger_type = 'fb_comment'
          join events e on e.type = 'feed' and e.payload->'value'->>'comment_id' = cr.comment_id
          where cr.public_reply_id is not null group by 1)
        select p.message as caption, p.permalink, p.picture_url as thumbnail_url, p.posted_at, p.views,
               p.viewers as reach, p.reactions as likes, p.comments, p.shares, p.clicks, coalesce(a.n, 0) as replies
        from fb_posts p left join answered a using (post_id)
        where p.account_id = $1::uuid and p.posted_at >= $2 order by p.posted_at desc""", acct, since)
    return [dict(r) for r in rows]


async def fb_followers(pool: asyncpg.Pool, acct: str, since: datetime) -> list[tuple[date, int]]:
    rows = await pool.fetch("select day, followers from fb_follower_days where account_id = $1::uuid and day >= $2 "
                            "order by day", acct, since.date())
    return [(r["day"], r["followers"]) for r in rows]


async def fb_daily(pool: asyncpg.Pool, acct: str, since: datetime) -> list[dict[str, Any]]:
    """Comments per day from other people, and how many the bot answered. Quiet days are zeros."""
    rows = await pool.fetch(f"""
        with days as (select generate_series(($2::timestamptz at time zone {TZ})::date,
                                             (now() at time zone {TZ})::date, interval '1 day')::date as day),
        got as (select (created_at at time zone {TZ})::date as day, count(*) as n from events
                where {FB_COMMENT} and created_at >= $2
                  and payload->'value'->'from'->>'id' is distinct from payload->>'entry_id' group by 1),
        sent as (select (cr.replied_at at time zone {TZ})::date as day, count(*) as n
                 from comment_replies cr join rules r on r.id = cr.rule_id
                 where r.account_id = $1::uuid and r.trigger_type = 'fb_comment' and cr.replied_at >= $2
                   and cr.public_reply_id is not null group by 1)
        select d.day, coalesce(g.n, 0) as comments, coalesce(s.n, 0) as replies
        from days d left join got g using (day) left join sent s using (day) order by d.day""", acct, since)
    return [dict(r) for r in rows]


async def fb_by_keyword(pool: asyncpg.Pool, acct: str, since: datetime) -> list[dict[str, Any]]:
    rows = await pool.fetch("""
        select r.keyword, count(*) as replies from comment_replies cr
        join rules r on r.id = cr.rule_id and r.account_id = $1::uuid and r.trigger_type = 'fb_comment'
        where cr.replied_at >= $2 and cr.public_reply_id is not null
        group by r.id, r.keyword order by replies desc, r.keyword limit 10""", acct, since)
    return [dict(r) for r in rows]
