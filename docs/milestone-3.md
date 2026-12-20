# Milestone 3: test keyword rules, public reply and DM button

What it does now:
- Only comments that contain a rule's keyword get a response. Others are logged as `no_keyword_match` and ignored.
- The commenter gets one private DM, rotating through the 10 DM variants without repeats, with a button
  (rotating label, e.g. "Send it to me"). Tapping it sends a `SEND_RESOURCE:<rule id>` postback; Milestone 4 handles that.
- A rotating public reply goes under the comment a few seconds later (5 placeholder variants in
  `content/variants/default.json`; edit them before going live).
- The DM never contains the resource. If Meta rejects the button, the same text goes out without it.

## 1. Database update
Supabase SQL Editor → run `migrations/0002_variant_bags_key.sql` (fixes the rotation table; safe, it had no data).

## 2. Add your first rule
```powershell
python scripts/rules.py add --keyword GUIDE --resource-name "the free guide" --resource-url https://your-link
python scripts/rules.py list
```
The first run also loads the default DM, public reply and nudge variants.
Options: `--media-id <post id>` for one post only, `--match word|contains|exact` (default `word`: "send the guide"
matches GUIDE, "guidebook" doesn't). Turn a rule off with `python scripts/rules.py off <rule id>`.

`TEST_MEDIA_ID` in `.env` still limits everything to one post, if set.

## 3. Test (restart uvicorn first)
1. From the second account, comment something **without** the keyword. Log: `comment skipped ... no_keyword_match`. No DM.
2. Comment **with** the keyword, e.g. "guide please". Log: `graph call op=private_reply status=200` →
   `private reply sent` → `graph call op=public_reply status=200`.
3. The DM arrives with a button; a public reply appears under the comment.
4. Comment the keyword again (a new comment): the DM text and button label should differ from the last one.
5. Tapping the button logs `event received type=postback`. Nothing is delivered yet; that's Milestone 4.

## If something's off
| Log shows | Meaning |
|---|---|
| `button reply rejected, sending text only` | Meta refused the button template in a private reply on this route. The DM still went out. Tell me; I'll switch to quick replies. |
| `public reply failed` | Usually a permission (`instagram_manage_comments`) issue. The DM is unaffected. |
| your own public reply shows up as `ignored` | Correct: the app skips its own comments. |
