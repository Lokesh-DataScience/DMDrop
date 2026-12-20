# app/db/leads.py — one lead per (contact, rule): awaiting_follow -> delivered | no_follow.
from dataclasses import dataclass
from datetime import datetime

import asyncpg


@dataclass(frozen=True)
class Lead:
    id: str
    status: str
    nudge_count: int
    delivered_at: datetime | None


async def get_or_create_lead(pool: asyncpg.Pool, contact_id: str, rule_id: str) -> Lead:
    row = await pool.fetchrow(
        """insert into leads (contact_id, rule_id, status) values ($1, $2::uuid, 'awaiting_follow')
           on conflict (contact_id, rule_id) do update set updated_at = now()
           returning id, status, nudge_count, delivered_at""",
        contact_id, rule_id,
    )
    assert row is not None
    return Lead(str(row["id"]), row["status"], row["nudge_count"], row["delivered_at"])


async def mark_delivered(pool: asyncpg.Pool, lead_id: str) -> None:
    await pool.execute(
        "update leads set status = 'delivered', delivered_at = now(), updated_at = now() where id = $1::uuid",
        lead_id)


async def mark_nudged(pool: asyncpg.Pool, lead_id: str) -> None:
    await pool.execute(
        """update leads set nudge_count = nudge_count + 1, last_nudge_at = now(), updated_at = now()
           where id = $1::uuid""", lead_id)


async def mark_no_follow(pool: asyncpg.Pool, lead_id: str) -> None:
    await pool.execute("update leads set status = 'no_follow', updated_at = now() where id = $1::uuid", lead_id)


async def reset_nudges(pool: asyncpg.Pool, contact_id: str, rule_id: str) -> None:
    """A new keyword comment is a fresh request: give them a fresh set of nudges for this resource."""
    await pool.execute(
        """update leads set nudge_count = 0, updated_at = now(),
             status = case when status = 'no_follow' then 'awaiting_follow' else status end
           where contact_id = $1 and rule_id = $2::uuid""",
        contact_id, rule_id,
    )
