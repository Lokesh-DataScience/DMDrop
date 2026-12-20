# Getting real events on the Facebook Login (Unified login / Page) route

Use this if your token came from "API setup with Unified login" or a system user.
Source: https://developers.facebook.com/docs/instagram-platform/webhooks (verify; Meta changes this)

The docs say all of these are needed for real (non-Test-button) events:
- The Page is subscribed to your app (`/me/subscribed_apps` with a Page token).
- The app is **Live** in the App Dashboard.
- The Instagram account is **public**, Professional, and linked to the Page.
- **Advanced Access** for comments webhooks. This normally needs App Review.

## 1. Page access token
Graph API Explorer → your app → token with your system user / user token → `GET me/accounts`
(or `GET <PAGE_ID>?fields=access_token`). Copy the Page's `access_token` and `id`.
In `.env`: `IG_ACCESS_TOKEN=<page token>`, `FB_PAGE_ID=<page id>`, `META_LOGIN_TYPE=facebook`.

## 2. Subscribe the Page (PowerShell)
```powershell
curl.exe -X POST "https://graph.facebook.com/v26.0/me/subscribed_apps?subscribed_fields=feed,messages,messaging_postbacks&access_token=<PAGE_TOKEN>"
# expect {"success":true}. If a field name is rejected, the error says which; drop it and retry.
curl.exe "https://graph.facebook.com/v26.0/me/subscribed_apps?access_token=<PAGE_TOKEN>"
# your app should be listed
```

## 3. Webhooks in the App Dashboard
App Dashboard → Webhooks (or the Configure webhooks section of the Unified login setup) → object **Instagram** →
callback `https://<tunnel>/webhook`, your `VERIFY_TOKEN` → subscribe **comments**, **messages**, **messaging_postbacks**.
With this route, the webhook signature uses the Meta **App secret** (App settings → Basic).

## 4. Live mode
App Dashboard → toggle to **Live**. It asks for a privacy policy URL and category first.
Going Live doesn't publish anything; it lets real webhooks flow.

## 5. Test in this order
1. DM your account from the second account. If `event received` with type `message` logs, delivery works.
2. Comment from the second account. If the DM event arrived but the comment didn't, the missing piece is
   **Advanced Access for comments** → App Review for `instagram_manage_comments` (free, needs a screencast).
