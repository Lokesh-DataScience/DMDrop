# app/db/settings.py — runtime switches stored in the database, so the phone panel can change them live.
import json
from typing import Any

import asyncpg


async def get_setting(pool: asyncpg.Pool, key: str, default: Any = None) -> Any:
    raw = await pool.fetchval("select value from app_settings where key = $1", key)
    return default if raw is None else json.loads(raw)


async def set_setting(pool: asyncpg.Pool, key: str, value: Any) -> None:
    await pool.execute(
        """insert into app_settings (key, value) values ($1, $2::jsonb)
           on conflict (key) do update set value = excluded.value, updated_at = now()""",
        key, json.dumps(value),
    )


async def is_paused(pool: asyncpg.Pool) -> bool:
    return bool(await get_setting(pool, "paused", False))
