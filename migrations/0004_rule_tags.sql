-- 0004_rule_tags.sql : tags a rule adds to everyone who comments its keyword, e.g. {guide, lead-magnet}.
alter table rules add column if not exists tags text[] not null default '{}';
create index if not exists contacts_fields_gin on contacts using gin (fields);
