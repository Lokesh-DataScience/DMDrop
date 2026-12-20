# app/api/tasks.py — POST /tasks/drain for serverless hosts: an external cron calls it with X-Drain-Secret.
import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.queue.worker import drain_once

router = APIRouter()


@router.post("/tasks/drain")
async def drain(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    x_drain_secret: Annotated[str | None, Header()] = None,
) -> Response:
    if not hmac.compare_digest((x_drain_secret or "").encode(), settings.drain_secret.get_secret_value().encode()):
        return Response("forbidden", status_code=403)
    deps = getattr(request.app.state, "deps", None)
    if deps is None:
        return Response("DATABASE_URL not set", status_code=503)
    n = await drain_once(deps)
    return JSONResponse({"processed": n})
