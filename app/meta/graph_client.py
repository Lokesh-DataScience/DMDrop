# app/meta/graph_client.py — Graph API calls, via graph.instagram.com or graph.facebook.com (see META_LOGIN_TYPE).
# Logs every call with its status (never the token).
# Docs: https://developers.facebook.com/docs/instagram-platform/private-replies/ (Instagram login)
#       https://developers.facebook.com/docs/messenger-platform/instagram/features/private-replies/ (Page)
import logging
import re
import time
from typing import Any, Protocol

import httpx

from app.lib.logging import log
from app.meta.errors import GraphError, TransientError, classify

logger = logging.getLogger("graph")
HOSTS = {
    "instagram": "https://graph.instagram.com",  # Instagram Login, IGAA... token, send as IG user ID
    "unified": "https://graph.facebook.com",    # Unified login, system-user EAA... token, send as IG user ID
    "facebook": "https://graph.facebook.com",   # Facebook Login, Page token, send as Page ID
}
_VERSION_RE = re.compile(r"^v\d+\.\d+$")


class Messenger(Protocol):
    async def send_private_reply(self, comment_id: str, text: str,
                                 button: tuple[str, str] | None = None) -> dict[str, Any]: ...

    async def reply_to_comment(self, comment_id: str, text: str) -> dict[str, Any]: ...

    async def send_message(self, igsid: str, text: str, button: tuple[str, str] | None = None,
                           link: tuple[str, str] | None = None) -> dict[str, Any]: ...

    async def profile_url(self) -> str | None: ...

    async def get_user_profile(self, igsid: str) -> dict[str, Any]: ...


def message_body(recipient: dict[str, str], text: str, button: tuple[str, str] | None,
                 link: tuple[str, str] | None = None) -> dict[str, Any]:
    """Pure. button = (title, postback payload). With a button, sends a button template.
    link = (title, https URL) adds a second button above it that opens a page."""
    if button is None:
        return {"recipient": recipient, "message": {"text": text}}
    title, payload = button
    buttons = [{"type": "web_url", "title": link[0], "url": link[1]}] if link else []
    buttons.append({"type": "postback", "title": title, "payload": payload})
    return {"recipient": recipient, "message": {"attachment": {"type": "template", "payload": {
        "template_type": "button", "text": text[:640], "buttons": buttons}}}}


def private_reply_body(comment_id: str, text: str, button: tuple[str, str] | None) -> dict[str, Any]:
    return message_body({"comment_id": comment_id}, text, button)


class GraphClient:
    def __init__(self, http: httpx.AsyncClient, token: str, version: str, sender_id: str,
                 login_type: str = "instagram") -> None:
        """sender_id is the IG account ID (instagram login) or the linked Facebook Page ID (facebook login)."""
        if not _VERSION_RE.match(version):
            raise ValueError(f"GRAPH_API_VERSION must look like v23.0, got {version!r}")
        if login_type not in HOSTS:
            raise ValueError(f"META_LOGIN_TYPE must be one of {sorted(HOSTS)}, got {login_type!r}")
        if not sender_id:
            raise ValueError("sender id missing: set FB_PAGE_ID when META_LOGIN_TYPE=facebook")
        self._http, self._token, self._version = http, token, version
        self._sender_id, self._base = sender_id, HOSTS[login_type]
        self._login_type = login_type
        self._profile_url: str | None = None

    async def _post(self, path: str, json: dict[str, Any], op: str) -> dict[str, Any]:
        return await self._call("POST", path, op, json=json)

    async def _call(self, method: str, path: str, op: str, json: dict[str, Any] | None = None,
                    params: dict[str, str] | None = None) -> dict[str, Any]:
        url = f"{self._base}/{self._version}/{path}"
        started = time.monotonic()
        try:
            r = await self._http.request(method, url, json=json, params=params,
                                         headers={"Authorization": f"Bearer {self._token}"})
        except httpx.HTTPError as exc:
            log(logger, "graph call failed", logging.ERROR, op=op, error=type(exc).__name__)
            raise TransientError(0, None, None, type(exc).__name__) from exc
        ms = int((time.monotonic() - started) * 1000)
        try:
            body: Any = r.json()
        except ValueError:
            body = {}
        if r.is_success:
            log(logger, "graph call", op=op, status=r.status_code, ms=ms)
            return body if isinstance(body, dict) else {}
        err = classify(r.status_code, body)
        log(logger, "graph call", logging.WARNING, op=op, status=r.status_code, ms=ms,
            error_type=type(err).__name__, code=err.code, subcode=err.subcode, error=err.message)
        raise err

    async def send_private_reply(self, comment_id: str, text: str,
                                 button: tuple[str, str] | None = None) -> dict[str, Any]:
        """One DM to the commenter, within 7 days of the comment. Returns recipient_id and message_id."""
        return await self._post(f"{self._sender_id}/messages", private_reply_body(comment_id, text, button),
                                op="private_reply")

    async def reply_to_comment(self, comment_id: str, text: str) -> dict[str, Any]:
        """Public reply under the comment. Returns the new comment's id."""
        return await self._post(f"{comment_id}/replies", {"message": text}, op="public_reply")

    async def reply_to_fb_comment(self, comment_id: str, text: str) -> dict[str, Any]:
        """Facebook Page: public reply under a comment (needs a Page token)."""
        return await self._post(f"{comment_id}/comments", {"message": text}, op="fb_comment_reply")

    async def send_message(self, igsid: str, text: str, button: tuple[str, str] | None = None,
                           link: tuple[str, str] | None = None) -> dict[str, Any]:
        """Normal DM. Only valid inside the 24h window after the user's last message or tap."""
        return await self._post(f"{self._sender_id}/messages", message_body({"id": igsid}, text, button, link),
                                op="send_message")

    async def profile_url(self) -> str | None:
        """Link to our own Instagram profile, looked up once. None if unknown: the caller goes on without it."""
        if self._profile_url is None and self._login_type != "facebook":  # there the sender is a Page
            try:
                me = await self._call("GET", self._sender_id, "own_username", params={"fields": "username"})
            except GraphError:
                return None
            if me.get("username"):
                self._profile_url = f"https://www.instagram.com/{me['username']}/"
        return self._profile_url

    async def get_user_profile(self, igsid: str) -> dict[str, Any]:
        """Needs the user's consent (they messaged or tapped). Includes is_user_follow_business."""
        return await self._call("GET", igsid, "user_profile",
                                params={"fields": "name,username,is_user_follow_business"})

    async def get_account(self, ig_id: str) -> dict[str, Any]:
        """Follower count of the Instagram account (or the Facebook Page)."""
        return await self._call("GET", ig_id, "account", params={"fields": "followers_count"})

    async def get_page_posts(self, page_id: str, fields: str, after: str | None) -> dict[str, Any]:
        """Facebook: one page of the Page's feed, newest first."""
        params = {"fields": fields, "limit": "50"}
        if after:
            params["after"] = after
        return await self._call("GET", f"{page_id}/feed", "fb_post_list", params=params)

    async def get_post_insights(self, post_id: str, metrics: tuple[str, ...]) -> dict[str, Any]:
        """Facebook: lifetime numbers of one post. Needs read_insights."""
        return await self._call("GET", f"{post_id}/insights", "fb_post_insights",
                                params={"metric": ",".join(metrics), "period": "lifetime"})

    async def get_media_page(self, ig_id: str, fields: str, after: str | None) -> dict[str, Any]:
        """One page of the account's posts, newest first."""
        params = {"fields": fields, "limit": "50"}
        if after:
            params["after"] = after
        return await self._call("GET", f"{ig_id}/media", "media_list", params=params)

    async def get_media_insights(self, media_id: str, metrics: tuple[str, ...]) -> dict[str, Any]:
        """Lifetime numbers of one post. Needs instagram_manage_insights."""
        return await self._call("GET", f"{media_id}/insights", "media_insights", params={"metric": ",".join(metrics)})
