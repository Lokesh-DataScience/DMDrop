# app/gate/follow_gate.py — live follow check. Fail closed: a permanent error or a missing field means
# "not following"; a temporary error is raised so the tap is retried (never delivered without a check).
import logging
from dataclasses import dataclass

from app.lib.logging import log
from app.meta.errors import GraphError
from app.meta.graph_client import Messenger

logger = logging.getLogger("follow_gate")
MAX_NUDGES = 3


@dataclass(frozen=True)
class FollowStatus:
    following: bool
    first_name: str | None
    username: str | None
    error: str | None = None


def first_name_of(name: object) -> str | None:
    if not isinstance(name, str) or not name.strip():
        return None
    return name.strip().split()[0][:40]


async def check_follow(messenger: Messenger, igsid: str) -> FollowStatus:
    try:
        p = await messenger.get_user_profile(igsid)
    except GraphError as err:
        if err.retryable:
            # Network blip or rate limit: nothing is sent and no nudge is used up; the worker retries the tap.
            log(logger, "profile lookup failed, will retry", logging.WARNING, error_type=type(err).__name__)
            raise
        log(logger, "profile lookup failed, treating as not following", logging.ERROR,
            error_type=type(err).__name__, code=err.code, error=err.message)
        return FollowStatus(False, None, None, error=type(err).__name__)
    raw = p.get("is_user_follow_business")
    if raw is not True and raw is not False:
        log(logger, "is_user_follow_business missing, treating as not following", logging.ERROR)
        return FollowStatus(False, first_name_of(p.get("name")), p.get("username"), error="field_missing")
    return FollowStatus(raw, first_name_of(p.get("name")), p.get("username"))
