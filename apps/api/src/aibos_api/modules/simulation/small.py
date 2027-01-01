"""What a SMALL change is (T369): may a draft be published after a short test?

PURE. `small_change(base, draft)` compares the draft with the last version that passed
the full test and returns what changed, or why the change is not small. Small is: at
most `MAX_ENTRIES` entries differ, and each is a service that is in both, whose price or
length changed, or the hours of one weekday (in both) or of one date (added, removed or
changed). Everything else needs the full test.

IT FAILS CLOSED. The allowed differences are taken out of the draft and what is left
must equal the base, whole document against whole document. So a section or a field this
file has never heard of is not small, with nothing to keep in step here. A free-text
`note` on a day is not its hours. Who stands behind a changed entry (`source`) and a
day's row id change with an ordinary edit, and say nothing to a customer: they are
allowed, and the entry still counts as one that changed."""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Any, Final

from aibos_api.modules.snapshots.document import SnapshotDocument

__all__ = ["MAX_ENTRIES", "NotSmall", "SmallChange", "small_change"]

MAX_ENTRIES: Final = 3
_SERVICE_FIELDS = ("price", "duration_minutes", "source")
_DAY_FIELDS = (
    "id",
    "source",
    "is_closed",
    "opens_at",
    "closes_at",
    "break_starts_at",
    "break_ends_at",
)


class NotSmall(StrEnum):
    """Why the full test is needed. Codes, never Brain text."""

    NOTHING_CHANGED = "nothing_changed"
    TOO_MANY = "too_many_changes"
    OTHER_DETAIL = "other_detail_changed"
    HOURS_WITHOUT_BOOKING = "hours_without_booking"


@dataclass(frozen=True)
class SmallChange:
    """The entries that differ. `lengths` are the ids of `services` whose length is
    another."""

    services: tuple[str, ...]
    lengths: tuple[str, ...]
    weekdays: tuple[str, ...]
    dates: tuple[date, ...]


def _take(entry: dict[str, Any], base: dict[str, Any], fields: tuple[str, ...]) -> None:
    for name in fields:
        entry[name] = base[name]


def small_change(
    base: SnapshotDocument, draft: SnapshotDocument
) -> SmallChange | NotSmall:
    was, now = base.model_dump(mode="json"), draft.model_dump(mode="json")
    if was == now:
        return NotSmall.NOTHING_CHANGED
    services: list[str] = []
    lengths: list[str] = []
    old_services = {s["id"]: s for s in was["services"]}
    for entry in now["services"]:
        old = old_services.get(entry["id"])
        if old is None or old == entry:
            continue
        services.append(entry["id"])
        if old["duration_minutes"] != entry["duration_minutes"]:
            lengths.append(entry["id"])
        _take(entry, old, _SERVICE_FIELDS)
    weekdays: list[str] = []
    old_days = {d["day"]: d for d in was["hours"]["weekly"]}
    for entry in now["hours"]["weekly"]:
        old = old_days.get(entry["day"])
        if old is None or old == entry:
            continue
        weekdays.append(entry["day"])
        _take(entry, old, _DAY_FIELDS)
    old_dates = {d["date"]: d for d in was["hours"]["dates"]}
    new_dates = {d["date"]: d for d in now["hours"]["dates"]}
    dates = sorted(
        on
        for on in old_dates.keys() | new_dates.keys()
        if old_dates.get(on) != new_dates.get(on)
    )
    notes_kept = all(
        (old_dates.get(on) or {}).get("note") == (new_dates.get(on) or {}).get("note")
        for on in dates
    )
    now["hours"]["dates"] = was["hours"]["dates"]
    if now != was or not notes_kept:
        return NotSmall.OTHER_DETAIL
    if len(services) + len(weekdays) + len(dates) > MAX_ENTRIES:
        return NotSmall.TOO_MANY
    configuration = draft.configuration
    if (weekdays or dates) and (configuration is None or not configuration.book):
        return NotSmall.HOURS_WITHOUT_BOOKING
    return SmallChange(
        tuple(services),
        tuple(lengths),
        tuple(weekdays),
        tuple(date.fromisoformat(on) for on in dates),
    )
