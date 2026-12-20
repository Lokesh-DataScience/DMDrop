# app/db/accounts.py — the connected IG account row. One account for now; the table allows more later.
import asyncpg


async def ensure_account(pool: asyncpg.Pool, ig_account_id: str) -> str:
    row = await pool.fetchrow(
        """insert into accounts (ig_account_id, token_ref) values ($1, 'IG_ACCESS_TOKEN')
           on conflict (ig_account_id) do update set ig_account_id = excluded.ig_account_id
           returning id""",
        ig_account_id,
    )
    assert row is not None
    return str(row["id"])
