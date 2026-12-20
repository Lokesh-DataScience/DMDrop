# tests/test_signature.py
import hashlib
import hmac

from app.api.signature import verify_signature

BODY = b'{"object":"instagram","entry":[]}'
SECRET = "s3cret"
GOOD = "sha256=" + hmac.new(SECRET.encode(), BODY, hashlib.sha256).hexdigest()


def test_valid_signature() -> None:
    assert verify_signature(BODY, GOOD, SECRET)


def test_uppercase_hex_accepted() -> None:
    assert verify_signature(BODY, "sha256=" + GOOD[7:].upper(), SECRET)


def test_tampered_body_rejected() -> None:
    assert not verify_signature(BODY + b" ", GOOD, SECRET)


def test_wrong_secret_rejected() -> None:
    assert not verify_signature(BODY, GOOD, "other")


def test_missing_or_malformed_header_rejected() -> None:
    assert not verify_signature(BODY, None, SECRET)
    assert not verify_signature(BODY, "", SECRET)
    assert not verify_signature(BODY, GOOD[7:], SECRET)  # no sha256= prefix
    assert not verify_signature(BODY, "sha1=" + GOOD[7:], SECRET)
