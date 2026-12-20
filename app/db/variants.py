# app/db/variants.py — pick the next variant for a pool with a persisted shuffle bag.
from dataclasses import dataclass

import asyncpg

from app.variants.shuffle_bag import draw


@dataclass(frozen=True)
class Variant:
    id: str
    body: str
    button_label: str | None


async def next_variant(pool: asyncpg.Pool, account_id: str, rule_id: str | None, pool_name: str) -> Variant | None:
    """Rule-specific variants if the rule has any, else the account's default pool. None if both are empty."""
    rows = await pool.fetch(
        """select id, body, button_label, rule_id from reply_variants
           where account_id = $1 and pool = $2 and active and (rule_id = $3 or rule_id is null)
           order by id""",
        account_id, pool_name, rule_id,
    )
    own = [r for r in rows if rule_id is not None and r["rule_id"] is not None]
    chosen_rows = own or [r for r in rows if r["rule_id"] is None]
    if not chosen_rows:
        return None
    by_id = {str(r["id"]): r for r in chosen_rows}
    key = f"{account_id}:{pool_name}:{rule_id if own else 'default'}"
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("insert into variant_bags (bag_key) values ($1) on conflict do nothing", key)
        bag = await conn.fetchrow("select remaining, last_variant_id from variant_bags where bag_key = $1 for update",
                                  key)
        assert bag is not None
        last = str(bag["last_variant_id"]) if bag["last_variant_id"] else None
        chosen, rest = draw(list(by_id), [str(x) for x in bag["remaining"]], last)
        await conn.execute(
            """update variant_bags set remaining = $2::uuid[], last_variant_id = $3::uuid, updated_at = now()
               where bag_key = $1""",
            key, rest, chosen,
        )
    r = by_id[chosen]
    return Variant(chosen, r["body"], r["button_label"])
