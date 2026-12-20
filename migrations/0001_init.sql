-- 0001_init.sql : v1 schema for comment-to-DM with follow gate.
-- Changes from the starting data model are marked "CHANGED" or "NEW" with the reason.

-- NEW: one row per connected IG professional account. Holds the token so refresh
-- (60-day expiry) has somewhere to live, and makes multi-account a later add, not a rewrite.
create table accounts (
  id              uuid primary key default gen_random_uuid(),
  ig_account_id   text not null unique,
  username        text,
  token_ref       text not null,            -- name of the secret / vault key, never the token itself
  token_expires_at timestamptz,
  created_at      timestamptz not null default now()
);

create table contacts (
  id               uuid primary key default gen_random_uuid(),
  account_id       uuid not null references accounts(id) on delete cascade,
  igsid            text not null,
  username         text,
  first_name       text,
  tags             text[] not null default '{}',
  fields           jsonb  not null default '{}',
  last_user_msg_at timestamptz,             -- start of the 24h window
  is_following     boolean,                 -- last observed value, informational only; gate re-checks live
  nudge_count      int not null default 0,  -- NEW: enforces the 3-nudge cap
  created_at       timestamptz not null default now(),
  unique (account_id, igsid)                -- CHANGED: igsid is page-scoped, so unique per account
);
create index contacts_tags_gin on contacts using gin (tags);

create table flows (
  id         uuid primary key default gen_random_uuid(),
  account_id uuid not null references accounts(id) on delete cascade,
  name       text not null,
  nodes      jsonb not null default '[]',
  edges      jsonb not null default '[]',
  created_at timestamptz not null default now()
);

create table rules (
  id           uuid primary key default gen_random_uuid(),
  account_id   uuid not null references accounts(id) on delete cascade,
  trigger_type text not null check (trigger_type in ('comment','dm','story_reply')),
  media_id     text,                         -- null = any post/reel
  keyword      text not null,
  match_mode   text not null default 'contains' check (match_mode in ('exact','contains','word')),
  flow_id      uuid references flows(id),
  resource_name text not null,               -- NEW: fills {resource}
  resource_url  text not null,               -- NEW: only ever read by the resource sender
  active       boolean not null default true,
  priority     int not null default 0,       -- NEW: deterministic winner when several rules match
  created_at   timestamptz not null default now()
);

-- NEW: variant pools per rule (dm, public, nudge). rule_id null = account default pool.
create table reply_variants (
  id           uuid primary key default gen_random_uuid(),
  account_id   uuid not null references accounts(id) on delete cascade,
  rule_id      uuid references rules(id) on delete cascade,
  pool         text not null check (pool in ('dm','public','nudge')),
  body         text not null check (octet_length(body) < 1000),
  button_label text check (char_length(button_label) <= 20),
  active       boolean not null default true
);

-- NEW: persistent shuffle-bag state, so rotation survives across stateless Worker invocations.
create table variant_bags (
  account_id      uuid not null references accounts(id) on delete cascade,
  rule_id         uuid,                      -- null = default pool
  pool            text not null,
  remaining       uuid[] not null default '{}',
  last_variant_id uuid,
  primary key (account_id, pool, rule_id)
);

create table flow_runs (
  id           uuid primary key default gen_random_uuid(),
  contact_id   uuid not null references contacts(id) on delete cascade,
  flow_id      uuid not null references flows(id),
  rule_id      uuid references rules(id),     -- NEW: which rule/resource this run is for
  current_node text,
  status       text not null default 'running' check (status in ('running','waiting','done','failed','stopped')),
  waiting_for  text,                          -- e.g. 'postback:SEND_RESOURCE', 'postback:FOLLOW_CHECK'
  updated_at   timestamptz not null default now()
);

-- Inbox + queue in one table. UNIQUE external_id makes every handler idempotent.
create table events (
  id           bigint generated always as identity primary key,
  external_id  text not null unique,
  type         text not null,
  payload      jsonb not null,
  status       text not null default 'pending' check (status in ('pending','processing','done','failed','ignored')),
  attempts     int not null default 0,
  next_attempt_at timestamptz not null default now(),   -- NEW: backoff for retries
  last_error   text,
  created_at   timestamptz not null default now()
);
create index events_pending on events (next_attempt_at) where status = 'pending';

-- NEW: one private reply per comment, enforced by the database rather than by code alone.
create table comment_replies (
  comment_id   text primary key,
  contact_id   uuid references contacts(id) on delete set null,
  rule_id      uuid references rules(id),
  replied_at   timestamptz not null default now()
);

create table messages_log (
  id          bigint generated always as identity primary key,
  contact_id  uuid references contacts(id) on delete cascade,
  direction   text not null check (direction in ('in','out')),
  kind        text,                           -- NEW: private_reply | public_reply | nudge | resource | text
  body        text,
  variant_id  uuid references reply_variants(id),  -- NEW: compare button-tap rates per variant
  api_status  int,                            -- NEW: Graph API response status for outbound
  sent_at     timestamptz not null default now()
);

-- NEW: explicit lead record, one per contact + rule, so "who got what" is a single query.
create table leads (
  id           uuid primary key default gen_random_uuid(),
  contact_id   uuid not null references contacts(id) on delete cascade,
  rule_id      uuid not null references rules(id),
  status       text not null check (status in ('awaiting_follow','delivered','no_follow')),
  delivered_at timestamptz,
  created_at   timestamptz not null default now(),
  unique (contact_id, rule_id)
);

-- Queue claim: safe with concurrent drainers (cron + waitUntil).
create or replace function claim_events(batch int default 10)
returns setof events language sql as $$
  update events set status = 'processing', attempts = attempts + 1
  where id in (
    select id from events
    where status = 'pending' and next_attempt_at <= now()
    order by id limit batch
    for update skip locked
  )
  returning *;
$$;
