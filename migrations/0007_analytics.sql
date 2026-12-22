-- 0007_analytics.sql : numbers for the Analytics tab, copied from Instagram every few hours.
-- One row per reel with its latest lifetime totals. Null = Instagram did not give a value.
create table if not exists ig_reels (
  media_id       text primary key,
  account_id     uuid not null references accounts(id) on delete cascade,
  caption        text not null default '',
  permalink      text,
  thumbnail_url  text,                       -- signed link that expires; refreshed on every sync
  posted_at      timestamptz not null,
  likes          bigint,
  comments       bigint,
  saves          bigint,
  shares         bigint,
  views          bigint,
  reach          bigint,
  avg_watch_ms   bigint,
  synced_at      timestamptz not null default now()
);
create index if not exists ig_reels_posted on ig_reels (account_id, posted_at desc);

-- One follower count per day (IST). Instagram has no history to download, so this grows from the first sync.
create table if not exists follower_days (
  account_id  uuid not null references accounts(id) on delete cascade,
  day         date not null,
  followers   bigint not null,
  primary key (account_id, day)
);

-- Lets the Analytics tab find which reel a comment was on.
create index if not exists events_comment_id on events ((payload->'value'->>'id')) where type = 'comments';
