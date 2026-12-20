# app/db/contacts.py — upsert by (account_id, igsid); delete_contact() for data-removal requests.
import json
from typing import Any

import asyncpg


async def upsert_contact(pool: asyncpg.Pool, account_id: str, igsid: str, username: str | None) -> str:
    row = await pool.fetchrow(
        """insert into contacts (account_id, igsid, username) values ($1, $2, $3)
           on conflict (account_id, igsid) do update
             set username = coalesce(excluded.username, contacts.username)
           returning id""",
        account_id, igsid, username,
    )
    assert row is not None
    return str(row["id"])


async def delete_contact(pool: asyncpg.Pool, contact_id: str) -> None:
    """Cascades to flow_runs, messages_log and leads."""
    await pool.execute("delete from contacts where id = $1", contact_id)


async def touch_window(pool: asyncpg.Pool, contact_id: str) -> None:
    """The user just messaged or tapped: the 24h messaging window restarts now."""
    await pool.execute("update contacts set last_user_msg_at = now() where id = $1", contact_id)


async def update_tags(pool: asyncpg.Pool, contact_id: str, add: list[str], remove: list[str] | None = None) -> None:
    await pool.execute(
        """update contacts set tags = array(
             select distinct t from unnest(array_cat(tags, $2::text[])) t where t <> all($3::text[]))
           where id = $1""",
        contact_id, add, remove or [],
    )


async def set_profile(pool: asyncpg.Pool, contact_id: str, first_name: str | None, username: str | None,
                      is_following: bool | None) -> None:
    await pool.execute(
        """update contacts set first_name = coalesce($2, first_name), username = coalesce($3, username),
             is_following = $4 where id = $1""",
        contact_id, first_name, username, is_following,
    )


async def window_open(pool: asyncpg.Pool, contact_id: str) -> bool:
    return bool(await pool.fetchval(
        "select last_user_msg_at > now() - interval '24 hours' from contacts where id = $1", contact_id))


async def merge_fields(pool: asyncpg.Pool, contact_id: str, set_: dict[str, Any],
                       set_if_absent: dict[str, Any] | None = None) -> None:
    """Custom fields: set_ overwrites; set_if_absent only fills keys the contact doesn't have yet."""
    await pool.execute(
        "update contacts set fields = ($3::jsonb || fields) || $2::jsonb where id = $1",
        contact_id, json.dumps(set_), json.dumps(set_if_absent or {}),
    )
