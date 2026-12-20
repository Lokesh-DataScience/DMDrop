# scripts/send_test_event.py — sends a signed fake comment webhook, to test locally or through the tunnel.
# Usage: python scripts/send_test_event.py [base_url]   (default http://localhost:8000)
import hashlib
import hmac
import json
import sys
import time

import httpx

from app.config import get_settings


def main() -> None:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
    s = get_settings()
    now = int(time.time())
    body = json.dumps({"object": "instagram", "entry": [{"id": s.ig_account_id, "time": now, "changes": [
        {"field": "comments", "value": {"id": f"test-{now}", "text": "GUIDE",
                                        "from": {"id": "test-user", "username": "tester"},
                                        "media": {"id": "test-media"}}}]}]}).encode()
    sig = "sha256=" + hmac.new(s.meta_app_secret.get_secret_value().encode(), body, hashlib.sha256).hexdigest()
    r = httpx.post(f"{base}/webhook", content=body,
                   headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig})
    print(r.status_code, r.text)


if __name__ == "__main__":
    main()
