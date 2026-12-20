# tests/test_webhook.py — challenge handshake and signed POST handling (no database).
import hashlib
import hmac
import json

from fastapi.testclient import TestClient

from tests.conftest import TEST_SECRET, TEST_VERIFY


def _sign(body: bytes) -> str:
    return "sha256=" + hmac.new(TEST_SECRET.encode(), body, hashlib.sha256).hexdigest()


def test_challenge_echoed_with_right_token(client: TestClient) -> None:
    r = client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": TEST_VERIFY,
                                        "hub.challenge": "12345"})
    assert r.status_code == 200
    assert r.text == "12345"


def test_challenge_rejected_with_wrong_token(client: TestClient) -> None:
    r = client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "nope",
                                        "hub.challenge": "12345"})
    assert r.status_code == 403


def test_challenge_rejected_without_subscribe_mode(client: TestClient) -> None:
    r = client.get("/webhook", params={"hub.verify_token": TEST_VERIFY, "hub.challenge": "1"})
    assert r.status_code == 403


def test_post_without_signature_is_401(client: TestClient) -> None:
    r = client.post("/webhook", content=b"{}")
    assert r.status_code == 401


def test_signed_post_returns_200(client: TestClient) -> None:
    body = json.dumps({"object": "instagram", "entry": []}).encode()
    r = client.post("/webhook", content=body, headers={"X-Hub-Signature-256": _sign(body)})
    assert r.status_code == 200


def test_drain_requires_secret(client: TestClient) -> None:
    assert client.post("/tasks/drain").status_code == 403
    assert client.post("/tasks/drain", headers={"X-Drain-Secret": "drain"}).status_code == 503  # no DB in tests
