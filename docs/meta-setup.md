# Meta app setup (Milestone 1)

Verify every name below against the current Instagram Messaging API docs; Meta renames things.

1. Instagram account switched to Professional (Business or Creator).
2. Create a Meta app, add the Instagram product (Instagram API with Instagram Login, or via a linked Facebook Page).
3. Development mode + Standard Access is enough for your own account. No app review needed yet.
4. Generate a long-lived token, store with `wrangler secret put IG_ACCESS_TOKEN`. Never paste it in chat.
5. Webhook callback: `https://<tunnel-or-worker>/webhook`, verify token = `VERIFY_TOKEN`.
6. Subscribe to fields: comments, messages, messaging_postbacks (names to verify).
7. Comment on your own post from a second account and confirm the event row lands in `events`.
