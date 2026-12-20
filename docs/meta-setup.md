# Milestone 1: verify the webhook with Meta

Meta changes dashboard labels often. If a menu name below doesn't match, look for the nearest equivalent
and check the current docs: https://developers.facebook.com/docs/instagram-platform/webhooks

## 1. Run locally
```bash
source .venv/bin/activate
pip install -e ".[dev]"          # picks up new deps
pytest                           # 17 should pass
uvicorn app.main:app --port 8000
```
Without `DATABASE_URL` the app still answers Meta and logs every event, it just doesn't store them.

## 2. Open a tunnel (second terminal)
```bash
cloudflared tunnel --url http://localhost:8000
```
Copy the `https://<random>.trycloudflare.com` URL. It changes every time you restart cloudflared,
so you'd have to re-enter it in Meta each time (a named tunnel or the Render URL fixes that later).

Check it from your machine:
```bash
curl "https://<random>.trycloudflare.com/webhook?hub.mode=subscribe&hub.verify_token=<your VERIFY_TOKEN>&hub.challenge=123"
# -> 123
python scripts/send_test_event.py https://<random>.trycloudflare.com
# -> 200 ok
```

## 3. Point Meta at it
1. developers.facebook.com → your app → **Instagram → API setup with Instagram login → Configure webhooks**.
2. Callback URL: `https://<random>.trycloudflare.com/webhook`
3. Verify token: the same value as `VERIFY_TOKEN` in `.env`. Click **Verify and save**.
   The uvicorn log shows `"webhook verify", "ok": true`.
4. Subscribe to the fields **comments**, **messages** and **messaging_postbacks**.
5. Use the **Test** button next to `comments`. The log should show `event received`, and no `bad signature`.

## 4. If you see "bad signature"
Instagram Login apps have their own **Instagram app secret** (Instagram → API setup with Instagram login →
Business login settings), separate from the Meta App secret under App settings → Basic.
Put whichever one makes the Test event pass into `META_APP_SECRET`, then restart uvicorn.

## 5. Real events from your account
- Your Instagram account must be Professional (Business or Creator) and connected in the app's API setup
  (generate token step), which also enables webhook delivery for that account.
- In development mode, real events arrive only for accounts with a role on the app. Comment on your own
  post from a second account to test. Verify the current rules in the docs if nothing arrives.

## Done when
- [ ] Meta shows the callback as verified
- [ ] Dashboard Test events log `event received`
- [ ] A real comment logs `event received`
- [ ] Once `DATABASE_URL` is set: the event is a row in `events` with `status = done`
