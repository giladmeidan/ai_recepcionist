"""A business's time zone, with its rules from the declared `tzdata` package (T061).

`ZoneInfo(name)` looks in the machine's zone directories first and only then in
`tzdata`, so a laptop, a CI runner and a container can hold different daylight-saving
rules for the same name. Scheduling must not depend on the machine: `business_zone`
reads the rules from the `tzdata` package the lock file pins, and refuses a name that
package does not list (`known_time_zones`, T050). It is the only way scheduling code
gets a zone.
"""

from functools import cache
from importlib.resources import files
from zoneinfo import ZoneInfo

from aibos_api.modules.identity.businesses import known_time_zones

__all__ = ["UnknownZone", "business_zone"]


class UnknownZone(ValueError):
    """The name is not in the `tzdata` package. The message carries no input."""

    def __init__(self) -> None:
        super().__init__("not a time zone of the tzdata package")


def business_zone(name: str) -> ZoneInfo:
    """The zone `name`, its rules from `tzdata` and never from the machine. Raises
    `UnknownZone` for a name that is not in the package's own list (case counts)."""
    if name not in known_time_zones():
        raise UnknownZone
    return _load(name)


@cache
def _load(name: str) -> ZoneInfo:
    # The package is the name's folders ("America/Argentina/Buenos_Aires" is the file
    # `Buenos_Aires` of `tzdata.zoneinfo.America.Argentina`), as the standard library
    # reads it.
    folders, _, resource = name.rpartition("/")
    package = ".".join(
        ["tzdata", "zoneinfo", *folders.split("/")]
        if folders
        else ["tzdata", "zoneinfo"]
    )
    with files(package).joinpath(resource).open("rb") as handle:
        return ZoneInfo.from_file(handle, key=name)
