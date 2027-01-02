"""How long old data is kept (T384): the approved defaults and the bounds."""

from pathlib import Path

import pytest
from aibos_api.core.retention_settings import (
    RetentionNotConfigured,
    RetentionSettings,
    load_retention_settings,
)


@pytest.fixture(autouse=True)
def nothing_set(monkeypatch: pytest.MonkeyPatch) -> None:
    for kind in RetentionSettings().days():
        monkeypatch.delenv(f"RETENTION_{kind.upper()}_DAYS", raising=False)


def test_the_periods_the_owner_approved_are_the_defaults() -> None:
    assert load_retention_settings(None).days() == {
        "chats": 365,
        "appointments": 730,
        "practice": 90,
        "files": 90,
        "suggestions": 365,
        "versions": 365,
        "jobs": 30,
    }


def test_a_period_is_read_from_the_environment_and_the_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env = tmp_path / ".env"
    env.write_text("RETENTION_CHATS_DAYS=400\nRETENTION_FILES_DAYS=30\n")
    monkeypatch.setenv("RETENTION_FILES_DAYS", "3650")
    days = load_retention_settings(env).days()
    assert (days["chats"], days["files"]) == (400, 3650)


@pytest.mark.parametrize("value", ["29", "3651", "0", "-365", "90.5", "", "a year"])
def test_a_period_outside_the_bounds_is_refused_by_its_name(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RETENTION_CHATS_DAYS", value)
    with pytest.raises(RetentionNotConfigured, match="RETENTION_CHATS_DAYS") as error:
        load_retention_settings(None)
    assert not value or value not in str(error.value).split("must")[0]
