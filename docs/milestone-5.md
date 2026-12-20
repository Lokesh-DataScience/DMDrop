# Milestone 5: tags and custom fields

## What gets saved automatically
**Tags** (on `contacts.tags`)
| Tag | When |
|---|---|
| `commented` | They commented a keyword |
| your rule's tags | Same moment, e.g. `guide`, `lead-magnet` (set with `--tag` on the rule) |
| `clicked` | They tapped a DM button |
| `awaiting_follow` | Nudged to follow |
| `delivered` | Got the resource (removes `awaiting_follow` / `no_follow`) |
| `no_follow` | Hit the 3-nudge cap without following |

**Custom fields** (on `contacts.fields`)
| Field | Meaning |
|---|---|
| `first_keyword`, `first_media_id`, `first_seen_at` | Their first keyword comment (never overwritten) |
| `last_keyword`, `last_media_id`, `last_comment_at` | Their latest keyword comment |
| `last_resource`, `last_delivered_at` | Latest resource they received |

You can add your own fields and tags by hand (below); later milestones (email capture) will add more.

## Setup
1. Supabase SQL Editor: run `migrations/0004_rule_tags.sql`.
2. Give an existing rule tags in SQL: `update rules set tags = '{guide,lead-magnet}' where keyword = 'GUIDE';`
   or add a new one: `python scripts/rules.py add --keyword PLAN --resource-name "the plan" --resource-url https://... --tag planner`
3. Restart uvicorn.

## Test
1. Comment the keyword from the second account and tap through to delivery.
2. `python scripts/contacts.py list` → the contact shows `commented`, your rule tags, `clicked`, `delivered`
   and the fields above.

## Contacts tool
```powershell
python scripts/contacts.py list --tag delivered                 # segment by tag
python scripts/contacts.py list --field last_keyword=GUIDE      # segment by field
python scripts/contacts.py show @username                       # tags, fields and every lead
python scripts/contacts.py tag @username --add vip --remove no_follow
python scripts/contacts.py field @username city=Pune            # "city=" with nothing after removes it
python scripts/contacts.py export leads.csv --tag delivered     # opens in Excel / Sheets
python scripts/contacts.py delete @username --yes               # data-removal requests
```
