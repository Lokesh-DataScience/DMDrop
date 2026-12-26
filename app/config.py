# app/config.py — typed settings from env vars / .env. Secrets never logged.
from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    meta_app_secret: SecretStr
    verify_token: SecretStr
    ig_access_token: SecretStr
    ig_account_id: str
    # Optional until the Supabase region is chosen. Without it, webhooks are verified and logged, not stored.
    database_url: SecretStr | None = None
    graph_api_version: str = "v27.0"
    # "instagram": Instagram API with Instagram Login (graph.instagram.com, IG user token, send as IG_ACCOUNT_ID).
    # "unified":  Unified login / system user (graph.facebook.com, EAA... token, send as IG_ACCOUNT_ID, no Page needed).
    # "facebook": Facebook Login via a Page (graph.facebook.com, PAGE access token, send as FB_PAGE_ID).
    meta_login_type: str = "unified"
    fb_page_id: str | None = None
    # Facebook Page comment replies (optional): Page access token with pages_manage_engagement etc.
    fb_page_token: SecretStr | None = None
    drain_secret: SecretStr
    run_worker_loop: bool = True
    worker_poll_seconds: float = 2.0
    # Fallback DM text if a rule has no DM variants, and an optional single post to limit testing to.
    private_reply_text: str = "Thanks for commenting! 👋 This is an automated test reply."
    test_media_id: str | None = None
    public_reply_jitter_max_s: float = 4.0
    # Seconds a new comment waits as "pending" before we answer it (Instagram and Facebook). 0 = answer at once.
    comment_reply_delay_s: float = Field(default=300.0, ge=0)
    # Phone control panel at /admin. Empty = panel switched off. Use a long passphrase: the panel is public.
    admin_password: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
