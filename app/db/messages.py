# app/db/messages.py — messages_log writes.
import asyncpg


async def log_message(pool: asyncpg.Pool, contact_id: str, direction: str, kind: str, body: str | None,
                      api_status: int | None = None, variant_id: str | None = None) -> None:
    await pool.execute(
        """insert into messages_log (contact_id, direction, kind, body, api_status, variant_id)
           values ($1, $2, $3, $4, $5, $6::uuid)""",
        contact_id, direction, kind, body, api_status, variant_id,
    )
