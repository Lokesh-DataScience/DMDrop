# Facebook Page: keyword comment → automatic comment reply

Someone comments your keyword on a Page post → the app replies under their comment with a rotating text
("Thanks {first_name}! 🙌"). One reply per comment, never to the Page's own comments. No DMs on Facebook.
Rules and reply texts are managed in the phone panel. The Pause switch covers Facebook too.

The hard part is the **Page access token**, so that's step 1.

## 1. Get a Page access token
The token must come from someone who manages the Page, and must include:
`pages_show_list`, `pages_read_engagement`, `pages_manage_metadata`, `pages_read_user_content`, `pages_manage_engagement`.

Earlier, `me/accounts` came back empty. That happens when the Facebook profile you're logged in with isn't
a Page admin, when the login dialog didn't have the Page ticked, or when the token lacks `pages_show_list`.
Pick the route that matches who controls the Page:

### Route A: your personal profile has full control of the Page
1. Graph API Explorer → Meta App = your app → **User or Page** = *Get User Access Token*.
2. Add the five permissions above → **Generate Access Token**. In the dialog, choose **Opt in to current/all Pages**
   and tick this Page.
3. Run `GET me/accounts`. Your Page should appear; copy its `id` and `access_token`.
4. Make it long-lived: open the token in the **Access Token Debugger** → *Extend Access Token*, then run
   `GET me/accounts` again with the extended user token. Page tokens from a long-lived user token don't expire.

### Route B: the Page belongs to the work Business account
Someone with admin access to that business does this in **Business Settings**:
1. **Accounts → Apps**: add your app to the business (or confirm it's there).
2. **Users → System users**: pick or create a system user → **Assign assets** → Pages → this Page → Full control.
3. Same system user → **Generate new token** → your app → tick the five permissions → Generate.
4. With that token, `GET me/accounts` lists the Page; its `access_token` is the Page token (doesn't expire).

If neither works, ask the work account admin to give your personal profile full control of the Page,
then use Route A.

## 2. Configure and check
`.env` (and later Render → Environment):
```
FB_PAGE_ID=<page id>
FB_PAGE_TOKEN=<page access token>    # never paste it in chat
```
```powershell
python scripts/meta_check.py fb subscribe
```
- `page lookup` shows your Page name.
- `token check` shows the Page's own id. If it shows a person, it's a user token, not a Page token.
- `subscribe feed` returns `{"success":true}`.

## 3. Webhooks in the App Dashboard
**What worked for this project:** the dashboard's Webhooks page couldn't be found, so the Page webhook was set
with the app-level API instead: `POST /{app-id}/subscriptions` (object `page`, field `feed`, same callback URL
and verify token, app access token).

Webhooks → object **Page** → same callback URL (`https://<name>.onrender.com/webhook`) and verify token →
subscribe the **feed** field. Same app, so the same `META_APP_SECRET` checks the signature.

## 4. Database and deploy
1. Supabase SQL Editor: run `migrations/0006_facebook_comments.sql` (adds Facebook rules and 5 default reply texts).
2. Upload the changed files to GitHub; Render redeploys. Add `FB_PAGE_ID` and `FB_PAGE_TOKEN` in Render → Environment.
   Render logs show `facebook page replies enabled` on start.

## 5. Use and test
1. Panel → Rules → + Add rule → Platform **Facebook Page** → keyword → Add.
2. Panel → Replies → **Facebook reply** tab to edit texts ({first_name} = commenter's first name).
3. From another Facebook profile, comment the keyword on a Page post. Within seconds a reply appears.
   Render logs: `fb comment replied`.
   **The app must be Live** (App Dashboard → publish, with a privacy policy URL; a public Google Doc worked).
   In Development mode, Page comment webhooks never arrived for ordinary commenters.

| Log shows | Meaning |
|---|---|
| nothing at all | Page not subscribed (step 2) or `feed` not ticked under the Page object (step 3). |
| `fb comment skipped ... no_keyword_match` | Working; the comment didn't contain a Facebook rule's keyword. |
| `PermanentError` code 200 or 10 | Token is missing `pages_manage_engagement` or `pages_read_user_content`. |
| `TokenError` code 190 | Token expired or isn't a Page token. Redo step 1. |
