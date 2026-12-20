# scripts/meta_check.py — checks the token and webhook subscription for the configured login type.
# Reads .env; prints status codes and Meta's responses, never the token.
# Usage:
#   python scripts/meta_check.py             # check token + list subscriptions
#   python scripts/meta_check.py subscribe   # also subscribe comments, messages, messaging_postbacks
import sys

import httpx

from app.config import get_settings
from app.meta.graph_client import HOSTS

FIELDS = "comments,messages,messaging_postbacks"


def show(label: str, r: httpx.Response) -> None:
    print(f"\n== {label}: HTTP {r.status_code}\n{r.text[:800]}")


def main() -> None:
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
