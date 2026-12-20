# scripts/meta_check.py — checks the token and webhook subscription for the configured login type.
# Reads .env; prints status codes and Meta's responses, never the token.
# Usage:
#   python scripts/meta_check.py             # check token + list subscriptions
#   python scripts/meta_check.py subscribe   # also subscribe comments, messages, messaging_postbacks
#   python scripts/meta_check.py fb           # check FB_PAGE_ID + FB_PAGE_TOKEN and the Page's subscriptions
#   python scripts/meta_check.py fb subscribe # also subscribe the Page's feed (comments) to this app
import sys

import httpx

from app.config import get_settings
from app.meta.graph_client import HOSTS

FIELDS = "comments,messages,messaging_postbacks"


def show(label: str, r: httpx.Response) -> None:
    print(f"\n== {label}: HTTP {r.status_code}\n{r.text[:800]}")


def check_fb(subscribe: bool) -> None:
    s = get_settings()
    if not s.fb_page_id or s.fb_page_token is None:
        raise SystemExit("Set FB_PAGE_ID and FB_PAGE_TOKEN in .env first")
    base = f"https://graph.facebook.com/{s.graph_api_version}"
    auth = {"Authorization": f"Bearer {s.fb_page_token.get_secret_value()}"}
    print(f"facebook page: {s.fb_page_id}  version: {s.graph_api_version}")
    with httpx.Client(timeout=20, headers=auth) as c:
        show("page lookup", c.get(f"{base}/{s.fb_page_id}", params={"fields": "id,name"}))
        show("token check (should be the Page itself)", c.get(f"{base}/me", params={"fields": "id,name"}))
        if subscribe:
            show("subscribe feed", c.post(f"{base}/{s.fb_page_id}/subscribed_apps",
                                          params={"subscribed_fields": "feed"}))
        show("current subscriptions", c.get(f"{base}/{s.fb_page_id}/subscribed_apps"))


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "fb":
        check_fb(len(sys.argv) > 2 and sys.argv[2] == "subscribe")
        return
    s = get_settings()
    host = HOSTS[s.meta_login_type]
    target = s.fb_page_id if s.meta_login_type == "facebook" else s.ig_account_id
    base = f"{host}/{s.graph_api_version}"
    auth = {"Authorization": f"Bearer {s.ig_access_token.get_secret_value()}"}
    print(f"login type: {s.meta_login_type}  host: {host}  version: {s.graph_api_version}  target id: {target}")
    with httpx.Client(timeout=20, headers=auth) as c:
        fields = "id,name" if s.meta_login_type == "facebook" else "id,username"
        show("account lookup", c.get(f"{base}/{target}", params={"fields": fields}))
        if len(sys.argv) > 1 and sys.argv[1] == "subscribe":
            sub_fields = "feed,messages,messaging_postbacks" if s.meta_login_type == "facebook" else FIELDS
            show("subscribe", c.post(f"{base}/{target}/subscribed_apps", params={"subscribed_fields": sub_fields}))
        show("current subscriptions", c.get(f"{base}/{target}/subscribed_apps"))


if __name__ == "__main__":
    main()
