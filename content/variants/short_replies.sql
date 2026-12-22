-- Short DM, public reply and follow-nudge texts. Run once in the Supabase SQL Editor; safe to run again.
-- Old default texts are switched off, not deleted, so Analytics keeps their numbers and you can turn them back on.
-- Texts you wrote for one specific rule are not touched.
begin;
create temp table short_texts (pool text, body text, button_label text) on commit drop;
insert into short_texts values
  ('dm', 'Tap below to get {resource} 👇', 'Send it'),
  ('dm', 'Want {resource}? Tap below.', 'Yes, send it'),
  ('dm', 'Thanks for commenting! Tap to get {resource}.', 'Get it'),
  ('dm', 'Hey! One tap and you get {resource} 🎁', 'Send it to me'),
  ('dm', 'Got your comment! Tap for {resource}.', 'Get it now'),
  ('nudge', 'Follow me first, then tap below 👇', 'I''ve followed'),
  ('nudge', 'One step left: follow me, then tap.', 'Done'),
  ('nudge', 'No follow yet. Follow me and tap again.', 'Check again'),
  ('public', 'Sent you a DM 📩', null),
  ('public', 'Check your DMs 👀', null),
  ('public', 'Just messaged you 🙌', null),
  ('public', 'It''s in your inbox ✨', null);

insert into reply_variants (account_id, pool, body, button_label)
select a.id, t.pool, t.body, t.button_label from accounts a cross join short_texts t
where not exists (select 1 from reply_variants v where v.account_id = a.id and v.rule_id is null
                  and v.pool = t.pool and v.body = t.body);

update reply_variants v set active = exists (select 1 from short_texts t where t.pool = v.pool and t.body = v.body)
where v.rule_id is null and v.pool in ('dm', 'nudge', 'public');
commit;

select pool, body, button_label from reply_variants
where rule_id is null and active and pool in ('dm', 'nudge', 'public') order by pool, body;
