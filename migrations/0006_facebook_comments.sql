-- 0006_facebook_comments.sql : Facebook Page keyword comment -> automatic public comment reply.
-- Facebook rules use trigger_type 'fb_comment'; their reply texts live in the 'fb_reply' pool.
alter table rules drop constraint if exists rules_trigger_type_check;
alter table rules add constraint rules_trigger_type_check
  check (trigger_type in ('comment', 'dm', 'story_reply', 'fb_comment'));

alter table reply_variants drop constraint if exists reply_variants_pool_check;
alter table reply_variants add constraint reply_variants_pool_check
  check (pool in ('dm', 'public', 'nudge', 'fb_reply'));

-- Default Facebook reply texts for each account that has none yet.
insert into reply_variants (account_id, pool, body)
select a.id, 'fb_reply', t.body
from accounts a
cross join (values
  ('Thanks {first_name}! 🙌'),
  ('Appreciate you, {first_name}! 💙'),
  ('Glad you liked it, {first_name}!'),
  ('Thank you for the comment, {first_name} 😊'),
  ('Love this, {first_name}! Thanks for being here 🙏')
) as t(body)
where not exists (select 1 from reply_variants v where v.account_id = a.id and v.pool = 'fb_reply');
