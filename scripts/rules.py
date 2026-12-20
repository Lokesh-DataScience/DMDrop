# scripts/rules.py — manage keyword rules until there's an admin UI.
#   python scripts/rules.py add --keyword GUIDE --resource-name "the free guide" --resource-url https://...
#        [--media-id 1789...] [--match word|contains|exact] [--priority 0] [--tag guide --tag lead-magnet]
#   python scripts/rules.py list
#   python scripts/rules.py off <rule_id>     /    on <rule_id>
# The first run also loads content/variants/default.json as the account's default variant pools.
import argparse
import asyncio
import json
from pathlib import Path

import asyncpg

from app.config import get_settings
from app.db.accounts import ensure_account

VARIANTS = Path(__file__).resolve().parent.parent / "content" / "variants" / "default.json"


async def seed_default_variants(conn: asyncpg.Connection, account_id: str) -> None:
    if await conn.fetchval("select count(*) from reply_variants where account_id = $1 and rule_id is null",
                           account_id):
        return
    data = json.loads(VARIANTS.read_text(encoding="utf-8"))
    n = 0
    for pool in ("dm", "public", "nudge", "fb_reply"):
        for v in data.get(pool, []):
            await conn.execute(
                "insert into reply_variants (account_id, pool, body, button_label) values ($1, $2, $3, $4)",
                account_id, pool, v["body"], v.get("button"),
            )
            n += 1
    print(f"loaded {n} default variants")


async def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--keyword", required=True)
    a.add_argument("--resource-name", required=True)
    a.add_argument("--resource-url", required=True)
    a.add_argument("--media-id")
    a.add_argument("--match", default="word", choices=["word", "contains", "exact"])
    a.add_argument("--priority", type=int, default=0)
    a.add_argument("--tag", action="append", default=[], help="tag added to commenters; repeatable")
    sub.add_parser("list")
    for name in ("on", "off"):
        sub.add_parser(name).add_argument("rule_id")
    args = p.parse_args()

    s = get_settings()
    if s.database_url is None:
        raise SystemExit("DATABASE_URL is not set")
    pool = await asyncpg.create_pool(s.database_url.get_secret_value(), statement_cache_size=0)
    assert pool is not None
    account_id = await ensure_account(pool, s.ig_account_id)
    async with pool.acquire() as conn:
        await seed_default_variants(conn, account_id)
        if args.cmd == "add":
            rid = await conn.fetchval(
                """insert into rules (account_id, trigger_type, media_id, keyword, match_mode,
                                      resource_name, resource_url, priority, tags)
                   values ($1, 'comment', $2, $3, $4, $5, $6, $7, $8) returning id""",
                account_id, args.media_id, args.keyword, args.match, args.resource_name, args.resource_url,
                args.priority, args.tag,
            )
            print(f"added rule {rid}")
        elif args.cmd in ("on", "off"):
            await conn.execute("update rules set active = $2 where id = $1::uuid and account_id = $3",
                               args.rule_id, args.cmd == "on", account_id)
            print(f"rule {args.rule_id} {args.cmd}")
        rows = await conn.fetch(
            """select id, active, keyword, match_mode, coalesce(media_id, 'any post') as media, resource_name, tags
               from rules where account_id = $1 order by created_at""", account_id)
        for r in rows:
            print(f"{r['id']}  {'ON ' if r['active'] else 'off'}  {r['keyword']!r:12} {r['match_mode']:8} "
                  f"{r['media']:20} -> {r['resource_name']}  tags={list(r['tags'])}")
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
