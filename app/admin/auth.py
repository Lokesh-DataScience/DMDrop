# app/admin/auth.py — single-password login for the control panel.
# Session = signed cookie "<expiry>.<hmac>". Changing ADMIN_PASSWORD logs every phone out.
import hashlib
import hmac
import time
from dataclasses import dataclass, field

from fastapi import Request

from app.config import Settings

COOKIE = "adm_session"
SESSION_S = 30 * 24 * 3600
MIN_PASSWORD_LEN = 12


def _key(s: Settings) -> bytes:
    assert s.admin_password is not None
    raw = s.admin_password.get_secret_value() + "|" + s.meta_app_secret.get_secret_value()
    return hashlib.sha256(raw.encode()).digest()


def make_session(s: Settings, now: float | None = None) -> str:
    exp = str(int((now or time.time()) + SESSION_S))
    return exp + "." + hmac.new(_key(s), exp.encode(), hashlib.sha256).hexdigest()


def valid_session(s: Settings, token: str | None, now: float | None = None) -> bool:
    if not token or s.admin_password is None or "." not in token:
        return False
    exp, sig = token.split(".", 1)
    good = hmac.new(_key(s), exp.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, good) and exp.isdigit() and int(exp) > (now or time.time())


def password_ok(s: Settings, given: str) -> bool:
    if s.admin_password is None:
        return False
    return hmac.compare_digest(given.encode(), s.admin_password.get_secret_value().encode())


def client_ip(request: Request) -> str:
    # Behind Cloudflare / Render the real client is in a header; only used for rate limiting.
    for h in ("cf-connecting-ip", "x-forwarded-for"):
        v = request.headers.get(h)
        if v:
            return v.split(",")[0].strip()
    return request.client.host if request.client else "?"


@dataclass
class LoginLimiter:
    """5 wrong passwords per IP, or 20 overall, per 15 minutes. In memory: resets on restart."""
    window_s: float = 900
    per_ip: int = 5
    overall: int = 20
    fails: dict[str, list[float]] = field(default_factory=dict)

    def _recent(self, key: str, now: float) -> list[float]:
        kept = [t for t in self.fails.get(key, []) if now - t < self.window_s]
        self.fails[key] = kept
        return kept

    def blocked(self, ip: str, now: float | None = None) -> bool:
        n = now or time.time()
        return len(self._recent(ip, n)) >= self.per_ip or len(self._recent("*", n)) >= self.overall

    def fail(self, ip: str, now: float | None = None) -> None:
        n = now or time.time()
        self._recent(ip, n).append(n)
        self._recent("*", n).append(n)


def same_origin(request: Request) -> bool:
    """Blocks cross-site form posts (on top of the SameSite cookie)."""
    origin = request.headers.get("origin") or request.headers.get("referer")
    if not origin:
        return True
    host = origin.split("://", 1)[-1].split("/", 1)[0]
    return host == request.headers.get("host")
