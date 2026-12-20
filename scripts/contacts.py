# scripts/contacts.py — look at, segment, edit, export and delete contacts until there's an admin UI.
#   python scripts/contacts.py list [--tag delivered] [--field last_keyword=GUIDE] [--limit 50]
#   python scripts/contacts.py show <username or igsid>
#   python scripts/contacts.py tag <username or igsid> --add vip [--remove no_follow]
#   python scripts/contacts.py field <username or igsid> city=Pune plan=pro     (key= with no value removes it)
#   python scripts/contacts.py export leads.csv [--tag delivered]
#   python scripts/contacts.py delete <username or igsid> --yes     (data-removal requests; also removes their log)
#   python scripts/contacts.py reset <username or igsid>            (testing: clear their leads, nudges and tags)
import argparse
import asyncio
import csv
import json
import sys

import asyncpg

from app.config import get_settings
from app.db.accounts import ensure_account

COLS = "c.id, c.igsid, c.username, c.first_name, c.tags, c.fields, c.is_following, c.last_user_msg_at, c.created_at"


def parse_kv(items: list[str]) -> dict[str, str]:
    out = {}
    for it in items:
        k, sep, v = it.partition("=")
        if not sep or not k:
            raise SystemExit(f"expected key=value, got {it!r}")
        out[k] = v
    return out


async def find(conn: asyncpg.Connection, account_id: str, who: str) -> asyncpg.Record:
    r = await conn.fetchrow(f"select {COLS} from contacts c where account_id = $1 and (igsid = $2 or username = $3)",
                            account_id, who, who.lstrip("@"))
    if r is None:
        raise SystemExit(f"no contact {who!r}")
    return r


async def query(conn: asyncpg.Connection, account_id: str, tag: str | None, fields: dict[str, str],
                limit: int | None) -> list[asyncpg.Record]:
    sql = f"select {COLS} from contacts c where account_id = $1"
    args: list[object] = [account_id]
    if tag:
        args.append(tag)
        sql += f" and ${len(args)} = any(tags)"
    if fields:
        args.append(json.dumps(fields))
        sql += f" and fields @> ${len(args)}::jsonb"
    sql += " order by created_at desc"
    if limit:
        sql += f" limit {int(limit)}"
    return await conn.fetch(sql, *args)


def show_row(r: asyncpg.Record) -> None:
    name = f"@{r['username']}" if r["username"] else r["igsid"]
    print(f"{name:24} tags={list(r['tags'])} fields={json.loads(r['fields']) if isinstance(r['fields'], str) else dict(r['fields'])}")


async def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--tag")
    ls.add_argument("--field", action="append", default=[])
    ls.add_argument("--limit", type=int, default=50)
    sub.add_parser("show").add_argument("who")
    t = sub.add_parser("tag")
    t.add_argument("who")
    t.add_argument("--add", action="append", default=[])
    t.add_argument("--remove", action="append", default=[])
    f = sub.add_parser("field")
    f.add_argument("who")
    f.add_argument("pairs", nargs="+")
    e = sub.add_parser("export")
    e.add_argument("path")
    e.add_argument("--tag")
    sub.add_parser("reset").add_argument("who")
    d = sub.add_parser("delete")
    d.add_argument("who")
    d.add_argument("--yes", action="store_true")
    args = p.parse_args()

    s = get_settings()
    if s.database_url is None:
        raise SystemExit("DATABASE_URL is not set")
    pool = await asyncpg.create_pool(s.database_url.get_secret_value(), statement_cache_size=0)
    assert pool is not None
    account_id = await ensure_account(pool, s.ig_account_id)
    async with pool.acquire() as conn:
        if args.cmd == "list":
            rows = await query(conn, account_id, args.tag, parse_kv(args.field), args.limit)
            for r in rows:
                show_row(r)
            print(f"{len(rows)} contact(s)")
        elif args.cmd == "show":
            r = await find(conn, account_id, args.who)
            show_row(r)
            leads = await conn.fetch("""select r.keyword, l.status, l.nudge_count, l.delivered_at from leads l
                                        join rules r on r.id = l.rule_id where l.contact_id = $1""", r["id"])
            for lead in leads:
                print(f"  lead {lead['keyword']}: {lead['status']} nudges={lead['nudge_count']} "
                      f"delivered={lead['delivered_at']}")
        elif args.cmd == "tag":
            r = await find(conn, account_id, args.who)
            await conn.execute(
                """update contacts set tags = array(select distinct t from unnest(array_cat(tags, $2::text[])) t
                   where t <> all($3::text[])) where id = $1""", r["id"], args.add, args.remove)
            show_row(await find(conn, account_id, args.who))
        elif args.cmd == "field":
            r = await find(conn, account_id, args.who)
            kv = parse_kv(args.pairs)
            sets = {k: v for k, v in kv.items() if v != ""}
            drops = [k for k, v in kv.items() if v == ""]
            await conn.execute("update contacts set (fields) = row((fields || $2::jsonb) - $3::text[]) where id = $1",
                               r["id"], json.dumps(sets), drops)
            show_row(await find(conn, account_id, args.who))
        elif args.cmd == "export":
            rows = await query(conn, account_id, args.tag, {}, None)
            keys = sorted({k for r in rows for k in json.loads(r["fields"])})
            with open(args.path, "w", newline="", encoding="utf-8") as fh:  # noqa: ASYNC230 — CLI script
                w = csv.writer(fh)
                w.writerow(["igsid", "username", "first_name", "tags", "is_following", "created_at", *keys])
                for r in rows:
                    fd = json.loads(r["fields"])
                    w.writerow([r["igsid"], r["username"], r["first_name"], " ".join(r["tags"]), r["is_following"],
                                r["created_at"].isoformat(), *[fd.get(k, "") for k in keys]])
            print(f"wrote {len(rows)} contact(s) to {args.path}")
        elif args.cmd == "reset":
            r = await find(conn, account_id, args.who)
            n = await conn.fetchval("with d as (delete from leads where contact_id = $1 returning 1) "
                                    "select count(*) from d", r["id"])
            await conn.execute("update contacts set tags = '{}', is_following = null where id = $1", r["id"])
            print(f"reset: removed {n} lead(s) and all tags; they can comment again to start fresh")
        elif args.cmd == "delete":
            r = await find(conn, account_id, args.who)
            if not args.yes:
                print("add --yes to delete this contact and their messages and leads:", file=sys.stderr)
                show_row(r)
                raise SystemExit(1)
            await conn.execute("delete from contacts where id = $1", r["id"])
            print("deleted")
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
