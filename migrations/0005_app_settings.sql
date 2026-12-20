-- 0005_app_settings.sql : small key/value settings changed from the control panel (e.g. pause automation).
create table if not exists app_settings (
  key        text primary key,
  value      jsonb not null,
  updated_at timestamptz not null default now()
);
