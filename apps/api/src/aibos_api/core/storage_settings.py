"""Where the file storage is and which key this process signs with (T378).

A class of its own, not `core.settings.Settings`, and one per key pair, so that the
API never loads the worker's pair and the worker never loads the API's: the pair a class
does not declare is not read into it. The address, the region and the bucket are shared.

Nothing here is loaded at import or needed at start: a caller that wants storage asks,
and gets `StorageNotConfigured` (whose text names settings, never a value) when a
setting is missing or wrong.
"""

import ipaddress
from pathlib import Path
from types import EllipsisType
from typing import Self
from urllib.parse import urlsplit

from pydantic import SecretStr, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from aibos_api.core import settings as core_settings

_BAD_ENDPOINT = (
    "STORAGE_ENDPOINT_URL must be an https:// address with no user name, query or "
    "fragment; http:// is accepted only on this machine (127.0.0.1 or localhost)."
)


class StorageNotConfigured(Exception):
    """This process has no storage it can use."""


def is_loopback(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _endpoint_is_allowed(url: str) -> bool:
    if "?" in url or "#" in url:
        return False
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 - raises ValueError for a port that is not a number
    except ValueError:
        return False
    if not parts.hostname or "@" in parts.netloc:
        return False
    return parts.scheme == "https" or (parts.scheme == "http" and is_loopback(url))


class _StorageSettings(BaseSettings):
    # No env_file here: the loaders pass it, so a direct call is hermetic in tests.
    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)

    storage_endpoint_url: str = ""
    storage_region: str = ""
    storage_bucket: str = ""

    @model_validator(mode="after")
    def _check_complete(self) -> Self:
        for name in type(self).model_fields:
            value = getattr(self, name)
            if isinstance(value, SecretStr):
                value = value.get_secret_value()
            if not value.strip():
                raise ValueError(f"{name.upper()} is not set. Run make up.")
        if not _endpoint_is_allowed(self.storage_endpoint_url):
            raise ValueError(_BAD_ENDPOINT)
        return self


class UploadStorageSettings(_StorageSettings):
    """The API's: the pair that signs uploads."""

    storage_upload_key_id: SecretStr = SecretStr("")
    storage_upload_key_secret: SecretStr = SecretStr("")

    @property
    def key_id(self) -> str:
        return self.storage_upload_key_id.get_secret_value()

    @property
    def key_secret(self) -> SecretStr:
        return self.storage_upload_key_secret


class ReadStorageSettings(_StorageSettings):
    """The worker's: the pair that reads and deletes."""

    storage_read_key_id: SecretStr = SecretStr("")
    storage_read_key_secret: SecretStr = SecretStr("")

    @property
    def key_id(self) -> str:
        return self.storage_read_key_id.get_secret_value()

    @property
    def key_secret(self) -> SecretStr:
        return self.storage_read_key_secret


def _load[T: _StorageSettings](cls: type[T], env_file: Path | EllipsisType | None) -> T:
    try:
        # Looked up here, so a test that points the settings elsewhere moves this too.
        path = core_settings.ENV_FILE if env_file is ... else env_file
        return cls(_env_file=path)
    except ValidationError as error:
        # Our own fixed text ("Value error, ..."); the input is never in it.
        reason = str(error.errors()[0]["msg"]).removeprefix("Value error, ")
    raise StorageNotConfigured(reason)


def load_upload_storage_settings(
    env_file: Path | EllipsisType | None = ...,
) -> UploadStorageSettings:
    """From the repo-root `.env` (the default) plus the environment; `None`: no file."""
    return _load(UploadStorageSettings, env_file)


def load_read_storage_settings(
    env_file: Path | EllipsisType | None = ...,
) -> ReadStorageSettings:
    return _load(ReadStorageSettings, env_file)
