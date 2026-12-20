# tests/conftest.py — test settings and a client with no database (lifespan not run).
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings, get_settings
from app.main import app

TEST_SECRET = "test-app-secret"
TEST_VERIFY = "test-verify-token"


def _settings() -> Settings:
    return Settings(
        meta_app_secret=SecretStr(TEST_SECRET),
        verify_token=SecretStr(TEST_VERIFY),
        ig_access_token=SecretStr("x"),
        ig_account_id="17841400000000000",
        drain_secret=SecretStr("drain"),
        database_url=None,
        _env_file=None,  # type: ignore[call-arg]
    )


@pytest.fixture
def client() -> Iterator[TestClient]:
    app.dependency_overrides[get_settings] = _settings
    yield TestClient(app)
    app.dependency_overrides.clear()
