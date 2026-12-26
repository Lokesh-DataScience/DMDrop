# Architecture

```
Meta webhook ──POST──> FastAPI /webhook
                         │ 1. verify X-Hub-Signature-256 (401 if bad)
                         │ 2. insert events (UNIQUE external_id, dupes dropped)
                         └ 3. return 200   (no Graph calls in the request)
queue worker (asyncio loop, or POST /tasks/drain from a cron)
   claim_events() ─ route by type
   comment  → rules/matcher → public reply + private reply (button only)
   postback → delivery/resource_sender → gate/follow_gate → resource | nudge | stop
   message  → update 24h window, resume waiting flow_run
```

## Key decisions
- **events table is inbox and queue.** `claim_events()` uses `FOR UPDATE SKIP LOCKED`, so two workers never double-process.
- **Comments wait before being answered.** `store_events` sets `next_attempt_at` to now + `COMMENT_REPLY_DELAY_S`
  (default 300) for new comments; `claim_events()` skips them until then. The wait is in the database, so restarts keep it.
- **Two ways to run the worker.** On a long-running host, `RUN_WORKER_LOOP=true` starts it inside the app. On serverless,
  set it false and have a cron call `POST /tasks/drain` with `X-Drain-Secret`.
- **comment_replies(comment_id PK)** enforces one private reply per comment in the database.
- **resource_sender is the single delivery path** and calls the follow gate itself; flows only ask it to deliver.
- **variant_bags** persists shuffle-bag state so rotation survives restarts and multiple workers.
- **accounts table** from day one so token refresh and later multi-account do not need a schema rewrite.

## Hosting (decide before Milestone 2 goes live)
- Dev: local uvicorn + Cloudflare Tunnel. Free.
- Prod: a long-running host fits best, because the worker loop needs to stay up. Free options change often,
  so verify current terms before choosing. Vercel works only with an external cron hitting `/tasks/drain`;
  check how often its free plan allows cron jobs, since a slow cron means slow DMs.
- Supabase free projects pause after a period of inactivity; the worker loop's polling keeps it awake.
