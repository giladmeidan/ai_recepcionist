"""How the real API and the webhook listener load the file storage (T378 review Q1):
the API takes the upload pair and nothing else, a missing or rejected setting is no
storage and a start that works, and the listener loads no storage setting at all."""

from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import pytest
from aibos_api import app as app_module
from aibos_api.app import create_app
from aibos_api.core import settings as settings_module
from aibos_api.core import storage_settings
from aibos_api.core.health import check_database
from aibos_api.core.settings import Settings
from aibos_api.core.storage_s3 import S3Storage
from aibos_api.modules.llm import _claude
from aibos_api.modules.llm.settings import LLMSettings
from fastapi import FastAPI
from fastapi.testclient import TestClient

STORAGE = {
    "STORAGE_ENDPOINT_URL": "http://127.0.0.1:1",
    "STORAGE_REGION": "us-east-1",
    "STORAGE_BUCKET": "documents",
    "STORAGE_UPLOAD_KEY_ID": "upload-id",
    "STORAGE_UPLOAD_KEY_SECRET": "upload-secret",
    "STORAGE_READ_KEY_ID": "read-id-marker",
    "STORAGE_READ_KEY_SECRET": "read-secret-marker",
}


@pytest.fixture
def loaded(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    make_settings: Callable[..., Settings],
) -> list[str]:
    """The storage environment of a set-up machine, a real process that needs nothing
    else, and the list of the storage settings classes it builds."""
    for name, value in STORAGE.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(settings_module, "ENV_FILE", tmp_path / "missing.env")
    monkeypatch.setattr(
        app_module,
        "load_settings",
        lambda: make_settings(app_env="local", llm_platform_daily_cap_usd=5),
    )
    monkeypatch.setattr(
        _claude,
        "load_llm_settings",
        lambda: LLMSettings(anthropic_api_key=None),
    )
    built: list[str] = []
    for cls in (
        storage_settings.UploadStorageSettings,
        storage_settings.ReadStorageSettings,
    ):

        def init(self: Any, *, _real: Any = cls.__init__, **values: Any) -> None:
            built.append(type(self).__name__)
            _real(self, **values)

        monkeypatch.setattr(cls, "__init__", init)
    return built


async def _database_is_fine() -> None:
    return None


def _starts(app: FastAPI) -> None:
    app.dependency_overrides[check_database] = _database_is_fine
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200


@pytest.mark.anyio
async def test_the_real_api_signs_uploads_with_the_upload_pair_only(
    loaded: list[str],
) -> None:
    app = create_app()
    storage = app.state.storage
    assert isinstance(storage, S3Storage) and app.state.storage_missing is None
    assert loaded == ["UploadStorageSettings"]
    signed = await storage.sign_upload(path="a/b", content_type="text/plain", size=1)
    credential = dict(parse_qsl(urlsplit(signed.url).query))["X-Amz-Credential"]
    assert credential.startswith("upload-id/")
    assert "read-id-marker" not in repr(vars(storage))
    _starts(app)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("STORAGE_ENDPOINT_URL", ""),
        ("STORAGE_UPLOAD_KEY_SECRET", ""),
        ("STORAGE_ENDPOINT_URL", "http://objects.example.test"),
        ("STORAGE_BUCKET", "Not A Bucket"),
    ],
    ids=[
        "no address",
        "no secret",
        "a refused address",
        "a bucket the library refuses",
    ],
)
def test_the_real_api_starts_with_no_storage_on_a_missing_or_rejected_setting(
    loaded: list[str], monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    app = create_app()
    assert app.state.storage is None
    assert "STORAGE_" in app.state.storage_missing
    for secret in ("upload-secret", "read-secret-marker", value or "upload-secret"):
        assert secret not in app.state.storage_missing
    _starts(app)


def test_an_app_given_settings_loads_no_storage(
    loaded: list[str], make_settings: Callable[..., Settings]
) -> None:
    assert create_app(make_settings()).state.storage is None
    assert loaded == []


def test_the_webhook_listener_loads_no_storage_setting(
    loaded: list[str],
    monkeypatch: pytest.MonkeyPatch,
    make_settings: Callable[..., Settings],
) -> None:
    monkeypatch.setattr(
        app_module,
        "load_settings",
        lambda: make_settings(
            app_env="local",
            llm_platform_daily_cap_usd=5,
            whatsapp_webhook_enabled=True,
            whatsapp_app_secret="a-real-app-secret-for-this-test",
            whatsapp_verify_token="a-real-verify-token-for-this-test",
            worker_database_url="postgresql://w:pw@127.0.0.1:1/db",
        ),
    )
    inner: Any = app_module.create_webhook_listener().inner
    assert inner.state.storage is None and inner.state.storage_missing is None
    assert loaded == []
