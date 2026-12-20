# Unified login (system-user EAA... token, no Page)

Your token starts with `EAA`, so it's a Facebook-host token: it only works on `graph.facebook.com`.
`graph.instagram.com` rejects it with error 190 "Cannot parse access token".
On this route Meta's docs say no Page is needed. Requests go to graph.facebook.com using your Instagram user ID.
Meta documents this route thinly, so `scripts/meta_check.py` tests each call and shows Meta's actual answer.

## .env
```
META_LOGIN_TYPE=unified
IG_ACCESS_TOKEN=<the EAA... system-user token>   # never paste it in chat
IG_ACCOUNT_ID=<your Instagram user ID, the 1784... number; same as entry.id in Milestone 1 logs>
GRAPH_API_VERSION=v27.0
META_APP_SECRET=<App secret from App settings → Basic>
# remove FB_PAGE_ID
```

## Check and subscribe
```powershell
python scripts/meta_check.py subscribe
```
- `account lookup` should return your id and username. A 190 error means the token is wrong or expired.
  Error 100 or 803 usually means `IG_ACCOUNT_ID` is wrong.
- `subscribe` should return `{"success":true}`.
- `current subscriptions` should list your app with comments, messages, messaging_postbacks.

## Then
1. Restart uvicorn and the tunnel. If the tunnel URL changed, update it in the Meta webhook settings.
2. DM your account from the second account. The log should show `event received` with type `message`.
3. Comment on the post. The log should go `event received` → `graph call` with `status: 200` → `private reply sent`.

If no event arrives at all, the remaining causes are, in order: the app is not Live, the account is not public,
or comments need Advanced Access (App Review). The DM-first test tells these apart.
