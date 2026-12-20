# app/api/tasks.py — POST /tasks/drain for serverless hosts: an external cron calls it with DRAIN_SECRET.
from fastapi import APIRouter, Header, Response

router = APIRouter()


@router.post("/tasks/drain")
async def drain(x_drain_secret: str | None = Header(default=None)) -> Response:
    # TODO(M1): check secret, run one queue.worker.drain_once() batch.
    return Response("not implemented", status_code=501)
