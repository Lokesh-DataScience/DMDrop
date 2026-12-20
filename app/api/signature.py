# app/api/signature.py — X-Hub-Signature-256 = "sha256=" + HMAC-SHA256(app secret, raw body).
def verify_signature(raw_body: bytes, header: str | None, app_secret: str) -> bool:
    """Pure. Use hmac.compare_digest. Missing or malformed header -> False."""
    raise NotImplementedError("M1")
