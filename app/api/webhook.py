# app/api/webhook.py — GET: answer hub.challenge. POST: verify signature, store events, return 200 fast.
from fastapi import APIRouter, Request, Response

router = APIRouter()


@router.get("/webhook")
async def verify(request: Request) -> Response:
    # TODO(M1): compare hub.verify_token to VERIFY_TOKEN (constant time), echo hub.challenge as plain text.
    return Response("not implemented", status_code=501)


@router.post("/webhook")
async def receive(request: Request) -> Response:
    # TODO(M1): raw = await request.body(); verify_signature -> 401 if bad;
    # enqueue (dedupe on external_id) -> 200. Processing happens in queue.worker, never inline.
    return Response("not implemented", status_code=501)
