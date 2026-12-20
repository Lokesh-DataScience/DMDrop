# app/api/signature.py — X-Hub-Signature-256 = "sha256=" + HMAC-SHA256(app secret, raw body).
import hashlib
import hmac

_PREFIX = "sha256="


def verify_signature(raw_body: bytes, header: str | None, app_secret: str) -> bool:
    """Pure. Constant-time compare. Missing or malformed header -> False."""
    if not header or not header.startswith(_PREFIX) or not app_secret:
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[len(_PREFIX):].strip().lower())
