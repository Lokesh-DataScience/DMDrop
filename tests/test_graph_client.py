# tests/test_graph_client.py — request shape and error mapping, with a mocked HTTP transport.
import json

import httpx
import pytest

from app.meta.errors import PermanentError, RateLimited, TokenError, TransientError, classify
from app.meta.graph_client import GraphClient


def _client(handler: httpx.MockTransport) -> GraphClient:
    return GraphClient(httpx.AsyncClient(transport=handler), "tok", "v23.0", "IGID")


async def test_private_reply_request_shape() -> None:
    seen: dict[str, object] = {}

    def handle(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"], seen["body"] = str(req.url), req.headers["authorization"], json.loads(req.content)
        return httpx.Response(200, json={"recipient_id": "u1", "message_id": "m1"})

    out = await _client(httpx.MockTransport(handle)).send_private_reply("c1", "hi")
    assert out == {"recipient_id": "u1", "message_id": "m1"}
    assert seen["url"] == "https://graph.instagram.com/v23.0/IGID/messages"
    assert seen["auth"] == "Bearer tok"
    assert seen["body"] == {"recipient": {"comment_id": "c1"}, "message": {"text": "hi"}}


async def test_error_response_raises_typed_error() -> None:
    def handle(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"code": 190, "message": "expired"}})

    with pytest.raises(TokenError):
        await _client(httpx.MockTransport(handle)).send_private_reply("c1", "hi")


async def test_network_error_is_transient() -> None:
    def handle(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=req)

    with pytest.raises(TransientError):
        await _client(httpx.MockTransport(handle)).send_private_reply("c1", "hi")


def test_placeholder_version_rejected() -> None:
    with pytest.raises(ValueError):
        GraphClient(httpx.AsyncClient(), "t", "vXX.0", "IGID")


@pytest.mark.parametrize(("status", "code", "cls"), [
    (400, 190, TokenError), (400, 4, RateLimited), (400, 613, RateLimited), (429, None, RateLimited),
    (500, None, TransientError), (400, 2, TransientError), (400, 10, PermanentError), (400, 100, PermanentError),
])
def test_classify(status: int, code: int | None, cls: type) -> None:
    body = {"error": {"code": code, "message": "x"}} if code is not None else {}
    err = classify(status, body)
    assert type(err) is cls
    assert err.retryable == (cls in (RateLimited, TransientError))


async def test_facebook_login_uses_page_on_graph_facebook() -> None:
    seen: dict[str, str] = {}

    def handle(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        return httpx.Response(200, json={"recipient_id": "u1", "message_id": "m1"})

    g = GraphClient(httpx.AsyncClient(transport=httpx.MockTransport(handle)), "tok", "v26.0", "PAGEID", "facebook")
    await g.send_private_reply("c1", "hi")
    assert seen["url"] == "https://graph.facebook.com/v26.0/PAGEID/messages"


def test_bad_login_type_or_missing_page_rejected() -> None:
    with pytest.raises(ValueError):
        GraphClient(httpx.AsyncClient(), "t", "v26.0", "X", "twitter")
    with pytest.raises(ValueError):
        GraphClient(httpx.AsyncClient(), "t", "v26.0", "", "facebook")


async def test_unified_login_uses_ig_id_on_graph_facebook() -> None:
    seen: dict[str, str] = {}

    def handle(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        return httpx.Response(200, json={"recipient_id": "u1", "message_id": "m1"})

    g = GraphClient(httpx.AsyncClient(transport=httpx.MockTransport(handle)), "tok", "v27.0", "IGID", "unified")
    await g.send_private_reply("c1", "hi")
    assert seen["url"] == "https://graph.facebook.com/v27.0/IGID/messages"


async def test_fb_comment_reply_request() -> None:
    seen: dict[str, object] = {}

    def handle(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["body"] = str(req.url), json.loads(req.content)
        return httpx.Response(200, json={"id": "r1"})

    g = GraphClient(httpx.AsyncClient(transport=httpx.MockTransport(handle)), "pagetok", "v27.0", "PAGE", "facebook")
    assert await g.reply_to_fb_comment("123_456", "Thanks!") == {"id": "r1"}
    assert seen == {"url": "https://graph.facebook.com/v27.0/123_456/comments", "body": {"message": "Thanks!"}}


async def test_message_with_follow_link_and_profile_lookup() -> None:
    seen: list[httpx.Request] = []

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"username": "lok", "id": "IGID"} if req.method == "GET" else {})

    g = GraphClient(httpx.AsyncClient(transport=httpx.MockTransport(handle)), "tok", "v27.0", "IGID", "unified")
    assert await g.profile_url() == await g.profile_url() == "https://www.instagram.com/lok/"
    assert len(seen) == 1  # looked up once
    await g.send_message("u", "hi", ("Done", "FOLLOW_CHECK:r"), ("Follow me", "https://www.instagram.com/lok/"))
    assert json.loads(seen[1].content)["message"]["attachment"]["payload"]["buttons"] == [
        {"type": "web_url", "title": "Follow me", "url": "https://www.instagram.com/lok/"},
        {"type": "postback", "title": "Done", "payload": "FOLLOW_CHECK:r"}]


async def test_profile_lookup_failure_means_no_link() -> None:
    client = _client(httpx.MockTransport(lambda _r: httpx.Response(400, json={"error": {"code": 100}})))
    assert await client.profile_url() is None
