"""T061: scheduling code reads a zone's rules from `tzdata`, never from the machine."""

import zoneinfo
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from importlib.resources import files
from pathlib import Path

import pytest
from aibos_api.modules.identity import businesses as zones
from aibos_api.modules.identity.businesses import known_time_zones
from aibos_api.modules.integrations.zones import UnknownZone, business_zone

SUMMER = datetime(2027, 7, 1, 12, 0, tzinfo=UTC)
WINTER = datetime(2027, 1, 15, 12, 0, tzinfo=UTC)


@pytest.fixture
def tz_state() -> Iterator[None]:
    """`reset_tzpath` and the caches are process-wide: always put them back."""
    saved = zoneinfo.TZPATH
    zones._load.cache_clear()
    zoneinfo.ZoneInfo.clear_cache()
    try:
        yield
    finally:
        zoneinfo.reset_tzpath(to=saved)
        zones._load.cache_clear()
        zoneinfo.ZoneInfo.clear_cache()


def test_zones_jerusalem_has_its_two_offsets() -> None:
    zone = business_zone("Asia/Jerusalem")
    assert zone.key == "Asia/Jerusalem"
    assert SUMMER.astimezone(zone).utcoffset() == timedelta(hours=3)
    assert WINTER.astimezone(zone).utcoffset() == timedelta(hours=2)


def test_zones_a_name_with_two_folders_is_found() -> None:
    zone = business_zone("America/Argentina/Buenos_Aires")
    assert WINTER.astimezone(zone).utcoffset() == timedelta(hours=-3)
    assert business_zone("UTC").key == "UTC"


@pytest.mark.parametrize("name", ["", "asia/jerusalem", "Mars/Olympus_Mons", "../x"])
def test_zones_a_name_tzdata_does_not_list_is_refused(name: str) -> None:
    with pytest.raises(UnknownZone) as caught:
        business_zone(name)
    assert name not in str(caught.value) or name == ""


@pytest.mark.usefixtures("tz_state")
def test_zones_a_planted_system_zone_is_not_used(tmp_path: Path) -> None:
    # A zone file on the machine that says Jerusalem is UTC+5 all year, found first.
    planted = tmp_path / "Asia" / "Jerusalem"
    planted.parent.mkdir()
    planted.write_bytes(files("tzdata.zoneinfo.Asia").joinpath("Dubai").read_bytes())
    zoneinfo.reset_tzpath(to=[str(tmp_path)])
    zoneinfo.ZoneInfo.clear_cache()
    # Control: the standard library does read the planted file, so the setup is real.
    assert WINTER.astimezone(zoneinfo.ZoneInfo("Asia/Jerusalem")).utcoffset() == (
        timedelta(hours=4)
    )
    zone = business_zone("Asia/Jerusalem")
    assert WINTER.astimezone(zone).utcoffset() == timedelta(hours=2)
    assert SUMMER.astimezone(zone).utcoffset() == timedelta(hours=3)


def test_zones_every_name_tzdata_lists_loads() -> None:
    for name in sorted(known_time_zones()):
        assert business_zone(name).key == name


@pytest.mark.usefixtures("tz_state")
def test_the_prompts_clock_does_not_use_a_planted_system_zone(tmp_path: Path) -> None:
    """Review R4: `now_block` tells the model today and the time; it reads the zone as
    scheduling does, so a machine file that says Jerusalem is UTC+4 changes nothing."""
    from aibos_api.modules.receptionist.prompt import now_block

    planted = tmp_path / "Asia" / "Jerusalem"
    planted.parent.mkdir()
    planted.write_bytes(files("tzdata.zoneinfo.Asia").joinpath("Dubai").read_bytes())
    zoneinfo.reset_tzpath(to=[str(tmp_path)])
    zoneinfo.ZoneInfo.clear_cache()
    assert WINTER.astimezone(zoneinfo.ZoneInfo("Asia/Jerusalem")).hour == 16  # control
    assert "today 2027-01-15 Friday 14:00;" in now_block(WINTER, "Asia/Jerusalem")
