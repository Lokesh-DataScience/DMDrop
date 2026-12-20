# app/meta/errors.py — map Graph API errors to types the worker can act on.
# Error codes come from Meta's Graph API error reference; verify against current docs if behaviour looks off.
from typing import Any

RATE_LIMIT_CODES = {4, 17, 32, 613}
TRANSIENT_CODES = {1, 2}
TOKEN_CODES = {190}


class GraphError(Exception):
    retryable = False

    def __init__(self, status: int, code: int | None, subcode: int | None, message: str) -> None:
        super().__init__(f"graph {status} code={code} subcode={subcode}: {message}")
        self.status, self.code, self.subcode, self.message = status, code, subcode, message


class TokenError(GraphError):
    """Expired or invalid token. Needs a refresh or a new token; retrying won't help."""


class RateLimited(GraphError):
    retryable = True


class TransientError(GraphError):
    retryable = True


class PermanentError(GraphError):
    """Bad request, missing permission, outside the window, comment too old, already replied, ..."""


def classify(status: int, body: Any) -> GraphError:
    err = body.get("error", {}) if isinstance(body, dict) else {}
    code = err.get("code") if isinstance(err.get("code"), int) else None
    subcode = err.get("error_subcode") if isinstance(err.get("error_subcode"), int) else None
    message = str(err.get("message", ""))[:300]
    if code in TOKEN_CODES:
        return TokenError(status, code, subcode, message)
    if code in RATE_LIMIT_CODES or status == 429:
        return RateLimited(status, code, subcode, message)
    if status >= 500 or code in TRANSIENT_CODES:
        return TransientError(status, code, subcode, message)
    return PermanentError(status, code, subcode, message)
