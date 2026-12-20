# app/db/client.py — asyncpg pool created in lifespan and stored on app.state (no hidden module globals).
import asyncpg
from fastapi import Request


async def create_pool(dsn: str) -> asyncpg.Pool:
    # statement_cache_size=0 keeps it working through Supabase's transaction pooler (pgbouncer).
    return await asyncpg.create_pool(dsn, min_size=1, max_size=5, statement_cache_size=0)


def get_pool(request: Request) -> asyncpg.Pool | None:
    pool: asyncpg.Pool | None = getattr(request.app.state, "pool", None)
    return pool
