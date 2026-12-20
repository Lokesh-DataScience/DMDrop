# Milestone 2: test the hardcoded private reply

What it does: any comment on your posts (or only on `TEST_MEDIA_ID`, if set) gets one fixed DM
(`PRIVATE_REPLY_TEXT`). Each comment gets at most one DM, even if Meta resends the webhook. Your own comments are ignored.

## 1. Database (Supabase)
1. Create the Supabase project in the region nearest your Render region.
2. SQL Editor → paste all of `migrations/0001_init.sql` → Run.
   (On an existing database with the Milestone 1 schema already applied, skip this; nothing changed.)
3. Project Settings → Database → Connection string → copy the **Session pooler** URI
   (port 5432; works on IPv4 networks). Put it in `.env` as `DATABASE_URL`, with your DB password filled in.

## 2. Env additions
```
GRAPH_API_VERSION=v27.0          # must look like vNN.0; the app refuses to start on the placeholder
PRIVATE_REPLY_TEXT=Thanks for commenting! This is an automated test reply.
TEST_MEDIA_ID=                   # recommended: the ID of one test post, so real followers aren't DMed yet
```
`IG_ACCOUNT_ID` must be your Instagram professional account's ID (the `entry.id` you saw in Milestone 1 logs).
The token needs `instagram_business_manage_messages` and `instagram_business_manage_comments`.

## 3. Run
```bash
pip install -e ".[dev]"
pytest                               # 31 pass; 3 DB tests skip unless TEST_DATABASE_URL is set
uvicorn app.main:app --port 8000     # log shows "database connected" and "worker loop started"
cloudflared tunnel --url http://localhost:8000   # re-enter the new URL in Meta if it changed
```

## 4. Test with a real comment
1. From a **second** Instagram account (one with a role on the app while in dev mode), comment on your post.
2. The log should show, in order: `event received` → `event processing` → `graph call` with `status: 200` → `private reply sent`.
3. The second account gets the DM in its message requests or inbox.
4. In Supabase: `select status from events order by id desc limit 1;` gives `done`,
   and `comment_replies` has a row for that comment.

Note: `scripts/send_test_event.py` uses a fake comment ID, so its Graph call fails with a permanent error.
That's expected and proves the error path; it won't retry.

## If it fails
| Log shows | Meaning |
|---|---|
| `TokenError` code 190 | Token expired or wrong. Generate a new one. |
| `PermanentError` code 10 or 200 | Missing permission, or the commenter has no role on the app in dev mode. |
| `PermanentError` other codes | Read `error` in the log; often comment too old or already replied. Not retried. |
| `RateLimited` / `TransientError` | Retried automatically with backoff, up to 5 attempts. |
