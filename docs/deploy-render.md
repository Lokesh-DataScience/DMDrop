# Deploy to Render (Singapore, free plan)

Render builds from a Git repo, so the code has to be in a **private** GitHub repo first.
`render.yaml` in this folder sets everything up except your secrets.

## 1. Put the code in a private GitHub repo
**Never upload `.env`.** It holds your tokens. `.gitignore` already excludes it for git.

Option A, no git needed:
1. github.com → **New repository** → name `insta-dm-automation` → **Private** → Create.
2. On the empty repo page: **uploading an existing file** → drag in everything from the unzipped folder
   **except `.env`, `.venv`, `__pycache__`** → Commit.
   (Drag the folder contents, so `render.yaml` and `app/` sit at the top level of the repo.)

Option B, git in PowerShell (from D:\insta-dm-automation):
```powershell
git init; git add .; git status   # check .env is NOT listed
git commit -m "Initial import"; git branch -M main
git remote add origin https://github.com/<you>/insta-dm-automation.git; git push -u origin main
```

## 2. Create the service from the Blueprint
1. dashboard.render.com → **New** → **Blueprint**.
2. Connect GitHub if asked, and give Render access to the `insta-dm-automation` repo.
3. Pick the repo. Render reads `render.yaml` and shows one web service, region Singapore, plan Free.
4. Fill in the secret values (copy from your local `.env`):
   `META_APP_SECRET`, `VERIFY_TOKEN`, `IG_ACCESS_TOKEN`, `IG_ACCOUNT_ID`, `DATABASE_URL`, `DRAIN_SECRET`,
   `ADMIN_PASSWORD`. Leave `TEST_MEDIA_ID` empty to reply on all posts, or set it to keep testing on one post.
   `DATABASE_URL` must be the Supabase **Session pooler** string (port 5432), not the direct one: Render has no IPv6.
5. **Apply**. The first build takes a few minutes. When it's live, open `https://<name>.onrender.com/health` → `{"status":"ok"}`.

## 3. Point Meta at Render
1. Meta App Dashboard → webhook settings (same place as before) → Callback URL:
   `https://<name>.onrender.com/webhook`, same verify token → **Verify and save**.
2. Comment the keyword from your second account; check Render → **Logs** for `event received` → `private reply sent`.
3. Phone panel: `https://<name>.onrender.com/admin`. Add it to your home screen now; this URL won't change.
4. Stop the local uvicorn so two copies don't run against the same database. (They wouldn't double-reply,
   because the database blocks it, but it's cleaner.)

## Free plan sleep
Free services sleep after 15 minutes with no traffic, and the next request waits ~1 minute to wake.
Meta may time out on that first webhook and resend it later; nothing is lost (duplicates are dropped), but that
first reply can be late, and the queue worker stops while asleep.

Fix for free: a free uptime pinger (for example cron-job.org or UptimeRobot) calling
`https://<name>.onrender.com/health` every 10 minutes. One always-on service uses ~744 of the 750 free hours a
month, so it fits as long as it's your only free service. Or pay for Render's smallest always-on instance.

## Updating later
Change code → push to GitHub (or upload the changed files) → Render redeploys automatically.
Database changes (new `migrations/*.sql`) still go in the Supabase SQL Editor by hand.
