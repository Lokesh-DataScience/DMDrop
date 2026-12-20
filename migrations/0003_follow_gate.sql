-- 0003_follow_gate.sql : nudge tracking per lead (contact + rule), so a cap on one resource
-- doesn't block a different one later. contacts.nudge_count from 0001 is left unused.
alter table leads add column if not exists nudge_count int not null default 0;
alter table leads add column if not exists last_nudge_at timestamptz;
alter table leads add column if not exists updated_at timestamptz not null default now();
