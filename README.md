# insta-dm-automation

Free, self-hostable comment-to-DM automation for Instagram (a lightweight ManyChat alternative).

**Stack:** Python 3.11+ · FastAPI · asyncpg on Supabase Postgres (free tier) · httpx · pytest · mypy strict.
**Current milestone:** 1 of 7 (Meta app created, webhook verified, all events logged). See `docs/milestones.md`.

## Layout
| Path | What lives there |
|---|---|
| `app/main.py` | FastAPI app; lifespan opens the DB pool and starts the queue worker loop |
| `app/config.py` | Typed settings from env vars (`META_APP_SECRET`, `VERIFY_TOKEN`, `IG_ACCESS_TOKEN`, `DATABASE_URL`, ...) |
| `app/api/` | Webhook GET challenge and POST receiver, `X-Hub-Signature-256` check, `/tasks/drain` for external cron |
| `app/queue/` | Insert events with `UNIQUE(external_id)` dedupe, claim and process them |
| `app/handlers/` | One handler per event type: comment, message, postback |
| `app/rules/` | Keyword rule matcher (pure) |
| `app/flows/` | Simple flow runner over `flows.nodes/edges` |
| `app/gate/` | Follow gate: `is_user_follow_business` check, nudges, cap of 3 |
| `app/delivery/` | **The only code path that sends a resource.** Re-checks the gate itself |
| `app/variants/` | Shuffle-bag rotation and `{first_name}` / `{resource}` rendering |
| `app/meta/` | Graph API client, typed errors, long-lived token refresh |
| `app/db/` | asyncpg pool and per-table repositories |
| `app/lib/` | Structured JSON logger (never logs secrets) |
| `migrations/` | SQL schema, applied in order |
| `content/variants/` | Default DM, public reply and nudge variant pools |
| `tests/` | Unit tests (signature, matcher, shuffle bag, flow runner, follow gate) |
| `docs/` | Architecture, Meta app setup, milestones |

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env              # fill in placeholders locally, never commit
# apply migrations/0001_init.sql in the Supabase SQL editor
uvicorn app.main:app --reload --port 8000
cloudflared tunnel --url http://localhost:8000   # public URL for the Meta webhook
pytest && mypy && ruff check .
```
