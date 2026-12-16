"""A business's time zone for billing, its rules from the declared `tzdata` package and
never from the machine (T061's rule; the same loader as `integrations/zones.py`, which
billing may not import, overview section 3)."""

from functools import cache
from importlib.resources import files
from zoneinfo import ZoneInfo

from aibos_api.modules.identity.businesses import known_time_zones

__all__ = ["business_zone"]


def business_zone(name: str) -> ZoneInfo:
    """The zone `name`; `ValueError` for a name the `tzdata` package does not list."""
    if name not in known_time_zones():
        raise ValueError("not a time zone of the tzdata package")
    return _load(name)


@cache
def _load(name: str) -> ZoneInfo:
    folders, _, resource = name.rpartition("/")
    package = ".".join(
        ["tzdata", "zoneinfo", *folders.split("/")]
        if folders
        else ["tzdata", "zoneinfo"]
    )
    with files(package).joinpath(resource).open("rb") as handle:
        return ZoneInfo.from_file(handle, key=name)
