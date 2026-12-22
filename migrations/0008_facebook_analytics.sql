-- 0008_facebook_analytics.sql : numbers for the Facebook side of the Analytics tab.
-- One row per Page post with its latest lifetime totals. Null = Facebook did not give a value.
create table if not exists fb_posts (
  post_id      text primary key,             -- '<page id>_<post id>', the same id the feed webhook sends
  account_id   uuid not null references accounts(id) on delete cascade,
  message      text not null default '',
  permalink    text,
  picture_url  text,                         -- signed link that expires; refreshed on every sync
  posted_at    timestamptz not null,
  reactions    bigint,
  comments     bigint,
  shares       bigint,
  views        bigint,
  viewers      bigint,
  clicks       bigint,
  synced_at    timestamptz not null default now()
);
create index if not exists fb_posts_posted on fb_posts (account_id, posted_at desc);

-- One Page follower count per day (IST), from the first sync on.
create table if not exists fb_follower_days (
  account_id  uuid not null references accounts(id) on delete cascade,
  day         date not null,
  followers   bigint not null,
  primary key (account_id, day)
);

-- Lets the Analytics tab find which post a Facebook comment was on.
create index if not exists events_fb_comment_id on events ((payload->'value'->>'comment_id')) where type = 'feed';
