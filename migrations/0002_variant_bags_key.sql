-- 0002_variant_bags_key.sql : fix variant_bags key.
-- 0001 used (account_id, pool, rule_id) as the primary key, but primary key columns can't be null
-- and rule_id is null for an account's default pool. Use one text key instead. The table holds no data yet.
drop table if exists variant_bags;
create table variant_bags (
  bag_key         text primary key,           -- '<account_id>:<pool>:<rule_id or default>'
  remaining       uuid[] not null default '{}',
  last_variant_id uuid,
  updated_at      timestamptz not null default now()
);

-- One public reply per comment, recorded next to the private reply.
alter table comment_replies add column if not exists public_reply_id text;
