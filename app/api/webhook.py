# app/api/webhook.py — GET: answer hub.challenge. POST: verify signature, store events, return 200 fast.
import hmac
import json
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.api.signature import verify_signature
from app.config import Settings, get_settings
from app.db.client import get_pool
from app.lib.logging import log
from app.queue.enqueue import parse_webhook, store_events

router = APIRouter()
logger = logging.getLogger("webhook")


@router.get("/webhook")
async def verify(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> Response:
    q = request.query_params
    mode, token, challenge = q.get("hub.mode"), q.get("hub.verify_token") or "", q.get("hub.challenge") or ""
    ok = mode == "subscribe" and hmac.compare_digest(token.encode(), settings.verify_token.get_secret_value().encode())
    log(logger, "webhook verify", ok=ok, mode=mode)
    if not ok:
        return Response("forbidden", status_code=403)
    return Response(challenge, media_type="text/plain")


@router.post("/webhook")
async def receive(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> Response:
    raw = await request.body()
    sig = request.headers.get("x-hub-signature-256")
    if not verify_signature(raw, sig, settings.meta_app_secret.get_secret_value()):
        log(logger, "bad signature", logging.WARNING, has_header=sig is not None, bytes=len(raw))
        return Response("invalid signature", status_code=401)
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        log(logger, "invalid json", logging.WARNING, bytes=len(raw))
        return Response("ok")  # signed but unparseable: 200 so Meta doesn't retry forever
    events = parse_webhook(body)
    for e in events:
        log(logger, "event received", object=body.get("object"), type=e.type, external_id=e.external_id)
    pool = get_pool(request)
    if pool is None:
        log(logger, "no DATABASE_URL, events not stored", logging.WARNING, count=len(events))
        return Response("ok")
    try:
        new = await store_events(pool, events, settings.comment_reply_delay_s)
        log(logger, "events stored", received=len(events), new=new)
    except Exception as exc:  # noqa: BLE001 — 500 so Meta retries; dedupe makes the retry safe
        log(logger, "store failed", logging.ERROR, error=repr(exc)[:200])
        return Response("store failed", status_code=500)
    return Response("ok")
