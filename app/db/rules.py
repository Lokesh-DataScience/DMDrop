# app/db/rules.py — active keyword rules for an account.
import asyncpg

from app.rules.matcher import Rule


def _rule(r: asyncpg.Record) -> Rule:
    return Rule(str(r["id"]), r["keyword"], r["match_mode"], r["media_id"], r["resource_name"],
                r["resource_url"], r["priority"], tuple(r["tags"] or ()))


async def active_rules(pool: asyncpg.Pool, account_id: str, trigger: str = "comment") -> list[Rule]:
    rows = await pool.fetch(
        """select id, keyword, match_mode, media_id, resource_name, resource_url, priority, tags
           from rules where account_id = $1 and trigger_type = $2 and active""",
        account_id, trigger,
    )
    return [_rule(r) for r in rows]


async def get_rule(pool: asyncpg.Pool, account_id: str, rule_id: str) -> Rule | None:
    """Any rule of this account, active or not: a button sent earlier should still work."""
    try:
        r = await pool.fetchrow(
            """select id, keyword, match_mode, media_id, resource_name, resource_url, priority, tags
               from rules where account_id = $1 and id = $2::uuid""", account_id, rule_id)
    except asyncpg.DataError:  # not a uuid
        return None
    if r is None:
        return None
    return _rule(r)
