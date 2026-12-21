from app.admin.event_view import details, merge_replies, own_activity, summary


def test_fb_comment_summary() -> None:
    p = {"entry_id": "99", "entry_time": 1766311200, "field": "feed",
         "value": {"from": {"id": "1", "name": "Asha"}, "message": "info", "item": "comment",
                   "verb": "add", "post_id": "99_5", "comment_id": "5_7", "created_time": 1766311200}}
    rows = dict(summary("feed", p))
    assert rows["From"] == "Asha" and rows["Comment"] == "info"
    assert rows["Action"] == "added" and rows["Created"] == "21 Dec 03:30:00 PM IST"


def test_ig_comment_and_message() -> None:
    p = {"entry_id": "17", "entry_time": 1766311200, "field": "comments",
         "value": {"id": "c1", "text": "🙌🏻", "from": {"id": "2", "username": "lk"}, "media": {"id": "m1"}}}
    assert dict(summary("comments", p)) == {"From": "lk", "Comment": "🙌🏻", "Post ID": "m1",
                                            "Received": "21 Dec 03:30:00 PM IST"}
    m = {"entry_id": "17", "sender": {"id": "5"}, "timestamp": 1766311200000, "message": {"mid": "x", "text": "hi"}}
    assert ("Time", "21 Dec 03:30:00 PM IST") in summary("message", m)
    assert ("Message ID", "x") in details(m)


def test_details_flatten_unknown_keys() -> None:
    rows = details({"value": {"some_thing": {"deep": [1]}, "flag": True, "empty": []}})
    assert ("Some thing › deep › 1", "1") in rows and ("Flag", "yes") in rows and ("Empty", "(none)") in rows


def test_own_activity() -> None:
    page = {"entry_id": "99", "value": {"from": {"id": "99"}, "item": "comment", "verb": "add"}}
    assert own_activity("feed", page) == "Comment reply sent"
    assert own_activity("feed", {"entry_id": "99", "value": {"from": {"id": "99"}, "item": "reaction"}}) \
        == "Your Page reacted"
    assert own_activity("feed", {"entry_id": "99", "value": {"from": {"id": "5"}, "item": "comment"}}) is None
    assert own_activity("comments", {"entry_id": "17", "value": {"from": {"id": "17"}}}) == "Comment reply sent"
    assert own_activity("message", {"message": {"is_echo": True}}) == "DM sent"
    assert own_activity("message", {"message": {"text": "hi"}}) is None


def _ev(etype: str, payload: dict, own: str | None = None) -> dict:
    return {"type": etype, "payload": payload, "own": own or own_activity(etype, payload), "created_at": None}


def test_fb_reply_folds_into_user_comment() -> None:
    user = _ev("feed", {"entry_id": "99", "value": {"from": {"id": "5"}, "item": "comment", "verb": "add",
                                                    "comment_id": "1_7", "message": "JOB"}})
    echo = _ev("feed", {"entry_id": "99", "value": {"from": {"id": "99"}, "item": "comment", "verb": "add",
                                                    "comment_id": "1_8", "parent_id": "1_7", "message": "Check DM"}})
    out = merge_replies([echo, user], {"1_7": {"replied_at": "t", "public_reply_id": "1_8"}})
    assert out == [user] and user["reply"]["text"] == "Check DM" and user["reply"]["public"]


def test_reply_echo_dropped_when_comment_is_off_page() -> None:
    echo = _ev("feed", {"entry_id": "99", "value": {"from": {"id": "99"}, "item": "comment", "verb": "add",
                                                    "comment_id": "1_8", "parent_id": "1_7"}})
    assert merge_replies([echo], {"x": {"public_reply_id": "1_8"}}) == []
    manual = _ev("feed", {"entry_id": "99", "value": {"from": {"id": "99"}, "item": "comment", "verb": "add",
                                                      "comment_id": "1_9"}})
    assert merge_replies([manual], {}) == [manual]  # a comment you typed yourself stays as one line


def test_ig_comment_shows_dm_and_reply() -> None:
    user = _ev("comments", {"entry_id": "17", "value": {"id": "c1", "from": {"id": "2"}, "text": "GUIDE"}})
    echo = _ev("comments", {"entry_id": "17", "value": {"id": "c2", "from": {"id": "17"}, "parent_id": "c1",
                                                        "text": "Sent!"}})
    out = merge_replies([echo, user], {"c1": {"replied_at": "t", "public_reply_id": "c2"}})
    assert out == [user] and user["reply"]["dm"] and user["reply"]["text"] == "Sent!"


def test_dm_echoes_fold_into_comment_and_tap() -> None:
    user = _ev("comments", {"entry_id": "17", "value": {"id": "c1", "from": {"id": "2"}, "text": "GUIDE"}})
    tap = _ev("postback", {"sender": {"id": "2"}, "postback": {"title": "Send it to me"}})
    dm1 = _ev("message", {"sender": {"id": "17"}, "recipient": {"id": "2"}, "message": {"is_echo": True, "text": "Hi"}})
    dm2 = _ev("message", {"sender": {"id": "17"}, "recipient": {"id": "2"}, "message": {"is_echo": True, "text": "Here"}})
    stray = _ev("message", {"sender": {"id": "17"}, "recipient": {"id": "9"}, "message": {"is_echo": True}})
    out = merge_replies([stray, dm2, tap, dm1, user], {})  # newest first
    assert out == [tap, user] and tap["dms"] == ["Here"] and user["dms"] == ["Hi"]
