# Test plan: Milestones 3 + 4 (keyword reply, button tap, follow gate, delivery, lead)

## 0. One-time setup
1. Supabase SQL Editor: run `migrations/0002_variant_bags_key.sql`, then `migrations/0003_follow_gate.sql`.
2. Add a rule (also loads the default DM, public reply and nudge variants on first run):
   ```powershell
   python scripts/rules.py add --keyword GUIDE --resource-name "the free guide" --resource-url https://your-link
   ```
3. Restart uvicorn and the tunnel (update the URL in Meta if it changed).

You need a second Instagram account (with a tester role while the app is in dev mode).
Start with that account **not following** you.

## 1. Keyword filter (M3)
Comment "nice post" → log `comment skipped ... no_keyword_match`. No DM.

## 2. Reply with button (M3)
Comment "guide please" → DM with a button + a public reply under the comment.
Log: `private reply sent` → `graph call op=public_reply status=200`.

## 3. Not following → nudge (M4)
Tap the DM button → log `user_profile` call, then `not following, nudged nudge=1`.
You get a nudge DM with an "I've followed" style button. **No link.**

## 4. Follow → delivery (M4)
Follow your account from the second account, then tap the nudge button →
`resource delivered`. The DM contains the link.
In Supabase: `select status, nudge_count from leads;` shows `delivered`;
`select tags from contacts;` shows `{delivered}`.

## 5. Nudge cap (M4)
With a third account (or unfollow and use a new rule), tap without following 4 times:
nudges 1, 2, 3, then the 4th tap sends nothing and logs `nudge cap reached`; tags become `{no_follow}`.
If that person follows later and taps again, they still get the link.

## Log lines that point to a problem
| Log shows | Meaning |
|---|---|
| `button reply rejected, sending text only` | Meta refused buttons in the first DM. Tell me; I'll switch to quick replies. |
| `profile lookup failed, treating as not following` with code 100 / consent text | Meta won't share the follow status yet. The tap should give consent; if this repeats, send me the log line. |
| `is_user_follow_business missing` | The route doesn't return the follow field. Send me the log line. |
| `outside 24h window` | The user's last tap or message was over 24h ago. Nothing is sent until they interact again. |
