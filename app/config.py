# app/config.py — typed settings from env vars / .env. Secrets never logged.
from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    meta_app_secret: SecretStr
    verify_token: SecretStr
    ig_access_token: SecretStr
    ig_account_id: str
    database_url: SecretStr
    graph_api_version: str = "vXX.0"
    drain_secret: SecretStr
    run_worker_loop: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
