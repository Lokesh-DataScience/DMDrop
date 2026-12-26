# Phone control panel

A password-protected panel at `/admin`, served by the same app. It works through the tunnel now and
through the Render URL later.

## Setup (once)
1. `pip install -e ".[dev]"` (adds two small packages: jinja2, python-multipart).
2. Supabase SQL Editor: run `migrations/0005_app_settings.sql` (stores the pause switch).
3. In `.env`: `ADMIN_PASSWORD=<a long passphrase, 12+ characters>`. Empty = panel off.
   The panel is reachable by anyone with the URL, so use something long and unique.
4. Restart uvicorn and the tunnel.

## Open it on your phone
Go to `https://<your-tunnel>.trycloudflare.com/admin` and sign in. You stay signed in for 30 days.
Changing `ADMIN_PASSWORD` signs out every device. 5 wrong passwords lock that device out for 15 minutes.

**Install it like an app**
- Android (Chrome): ⋮ menu → *Install app* (or *Add to Home screen*).
- iPhone (Safari): Share → *Add to Home Screen*.

Note: the quick tunnel URL changes every restart, so a home-screen icon made now stops working when it does.
Make the icon again after moving to Render (fixed URL).

## What's in it
| Tab | You can |
|---|---|
| Home | See at a glance if the bot is working, what needs fixing (failed events, expired token, stuck queue, no active rule, nothing arriving from Meta), the latest people and where each one is, and recent activity. **Pause / resume** all replies. |
| Rules | Add, edit, turn on/off, delete keyword rules (keyword, match type, resource name + link, post, tags, priority). |
| Replies | Edit the DM + button, public reply and follow-nudge texts; default or per rule; on/off; delete. |
| Contacts | Search, filter by tag, open a contact (tags, fields, leads, conversation), add/remove tags, set fields, reset, delete, export CSV. |
| Analytics | **Reels**: rank reels by views, likes, comments, shares, saves, engagement or follows via the bot; follower chart. **Automation**: people per day, where they drop off, results per keyword and DM text, busiest hours. |
| Logs | Every webhook event with status and payload; retry failed ones. |

New comments wait 5 minutes as **pending** before the reply and DM go out; the log entry shows the time.
Button taps are answered at once. To change the wait, set `COMMENT_REPLY_DELAY_S` (seconds) in Render.
Pausing also covers comments that are still waiting: if the bot is paused when their time comes, they get no reply.

While paused, comments and button taps are logged but get no reply. DMs still update the 24h window.
