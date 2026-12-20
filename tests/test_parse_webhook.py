# tests/test_parse_webhook.py — payload flattening and stable external ids (the dedupe key).
from app.queue.enqueue import parse_webhook
from app.queue.worker import is_own_event

OWN = "17841400000000000"

COMMENT = {"object": "instagram", "entry": [{"id": OWN, "time": 1, "changes": [
    {"field": "comments", "value": {"id": "c1", "text": "GUIDE", "from": {"id": "u1", "username": "a"},
                                    "media": {"id": "m1"}}}]}]}

MESSAGING = {"object": "instagram", "entry": [{"id": OWN, "time": 1, "messaging": [
    {"sender": {"id": "u1"}, "recipient": {"id": OWN}, "timestamp": 1, "message": {"mid": "mid.1", "text": "hi"}},
    {"sender": {"id": "u1"}, "recipient": {"id": OWN}, "timestamp": 2,
     "postback": {"mid": "mid.2", "title": "Send it", "payload": "SEND_RESOURCE"}},
]}]}


def test_comment_change() -> None:
    [e] = parse_webhook(COMMENT)
    assert (e.type, e.external_id) == ("comments", "comments:c1")
    assert e.payload["value"]["text"] == "GUIDE"


def test_messages_and_postbacks() -> None:
    a, b = parse_webhook(MESSAGING)
    assert (a.type, a.external_id) == ("message", "message:mid.1")
    assert (b.type, b.external_id) == ("postback", "postback:mid.2")


def test_same_payload_gives_same_ids() -> None:
    assert [e.external_id for e in parse_webhook(MESSAGING)] == [e.external_id for e in parse_webhook(MESSAGING)]


def test_event_without_id_gets_stable_fingerprint() -> None:
    body = {"entry": [{"id": OWN, "changes": [{"field": "mentions", "value": {"media_id": "m9"}}]}]}
    assert parse_webhook(body)[0].external_id == parse_webhook(body)[0].external_id
    assert parse_webhook(body)[0].external_id.startswith("mentions:")


def test_empty_or_odd_bodies() -> None:
    assert parse_webhook({}) == []
    assert parse_webhook({"entry": [{"id": "x"}]}) == []


def test_own_events_are_detected() -> None:
    assert is_own_event({"message": {"is_echo": True}}, OWN)
    assert is_own_event({"sender": {"id": OWN}}, OWN)
    assert is_own_event({"value": {"from": {"id": OWN}}}, OWN)
    assert not is_own_event({"sender": {"id": "u1"}, "message": {"mid": "x"}}, OWN)
