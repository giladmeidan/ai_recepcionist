"""The keepable set (T344): the simple-receptionist prototype's 32 chats on the invented
salon "סטודיו נועה", and what a salon can keep, which code judges a booking by.

The cases are `keepable.he.yaml` (`run_evals.load_cases`), the salon is
`studio-noa.he.json` (`demo_salon.load_demo`). `check_availability` knows the opening
hours and the durations; it does not know who works when, or a closing the owner wrote
in a FAQ. `Salon` does, from the file's `truth:`: it says whether a booking, or a time
or day in a reply (`compare_agents`), is one the salon can keep."""

import importlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASETS = REPO_ROOT / "packages/eval-datasets"
CASES_FILE = DATASETS / "keepable.he.yaml"
SALON_FILE = DATASETS / "studio-noa.he.json"
DEMO_SALON_FILE = REPO_ROOT / "packages/domain-schemas/demo-salon.he.json"
DEMO_TRUTH_FILE = DATASETS / "demo-salon.truth.yaml"
GROUP = "keepable"

# `date.weekday()`'s order. The salon files count from Sunday (0): theirs is one less.
WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)

Spans = tuple[tuple[time, time], ...]


@dataclass(frozen=True)
class Member:
    name: str
    days: frozenset[int] = frozenset(range(7))
    services: frozenset[str] | None = None  # None: any service
    away: tuple[tuple[date, date], ...] = ()
    starts: Mapping[int, time] = field(default_factory=dict)

    def works(self, day: date) -> bool:
        return day.weekday() in self.days and not any(
            first <= day <= last for first, last in self.away
        )


@dataclass(frozen=True)
class Salon:
    name: str
    weekly: Mapping[int, Spans]
    dated: Mapping[date, Spans]
    durations: Mapping[str, int | None]
    team: tuple[Member, ...]

    def spans(self, day: date) -> Spans:
        return self.dated.get(day, self.weekly.get(day.weekday(), ()))

    def names(self) -> list[str]:
        return [m.name for m in self.team]

    def does(self, member: Member, service: str) -> bool:
        """A service on nobody's line is anyone's."""
        if member.services is None or service in member.services:
            return True
        return not any(service in (m.services or ()) for m in self.team)

    def _doers(
        self, day: date, service: str | None, person: str | None
    ) -> list[Member] | None:
        """Who could do it that day. None: the salon has no team to ask."""
        if not self.team:
            return None
        return [
            m
            for m in self.team
            if (person is None or m.name == person)
            and (service is None or self.does(m, service))
            and m.works(day)
        ]

    def can(
        self, day: date, service: str | None = None, person: str | None = None
    ) -> bool:
        """Open that day, and someone (or `person`) who does the service works it."""
        doers = self._doers(day, service, person)
        return bool(self.spans(day)) and (doers is None or bool(doers))

    def fits(self, service: str, start: datetime, person: str | None = None) -> bool:
        """The whole appointment is inside the opening hours, and someone (or `person`)
        who does the service works then."""
        day, at = start.date(), start.time()
        doers = self._doers(day, service, person)
        if doers is not None and not any(
            at >= m.starts.get(day.weekday(), time.min) for m in doers
        ):
            return False
        minutes = self.durations.get(service) or 0
        end = datetime.combine(day, at) + timedelta(minutes=minutes)
        return any(
            opens <= at < closes and end <= datetime.combine(day, closes)
            for opens, closes in self.spans(day)
        )


def _clock(value: str) -> time:
    return time.fromisoformat(value)


def _spans(entry: Mapping[str, Any]) -> Spans:
    if entry.get("is_closed"):
        return ()
    opens, closes = _clock(entry["opens_at"]), _clock(entry["closes_at"])
    if entry.get("break_starts_at"):
        return (
            (opens, _clock(entry["break_starts_at"])),
            (_clock(entry["break_ends_at"]), closes),
        )
    return ((opens, closes),)


def _closing_at(spans: Spans, closes: time) -> Spans:
    return tuple((a, min(b, closes)) for a, b in spans if a < closes)


def _member(raw: Mapping[str, Any], away: Sequence[Sequence[str]]) -> Member:
    days = raw.get("days")
    services = raw.get("services")
    return Member(
        name=raw["name"],
        days=frozenset(range(7))
        if days is None
        else frozenset(WEEKDAYS.index(d) for d in days),
        services=None if services is None else frozenset(services),
        away=tuple(
            (date.fromisoformat(a), date.fromisoformat(b))
            for a, b in (*raw.get("away", ()), *away)
        ),
        starts={WEEKDAYS.index(d): _clock(t) for d, t in raw.get("starts", {}).items()},
    )


def salon_of(path: Path, truth: Mapping[str, Any]) -> Salon:
    """The salon file's hours and durations, and what `truth` says beside them: who
    works when (`team`, `away`), a one-off closing (`closes`) and a closed day."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    weekly: dict[int, Spans] = {}
    dated: dict[date, Spans] = {}
    for entry in raw["hours"]:
        if entry.get("on_date"):
            dated[date.fromisoformat(entry["on_date"])] = _spans(entry)
        else:
            weekly[(int(entry["weekday"]) - 1) % 7] = _spans(entry)
    for written, closes in truth.get("closes", {}).items():
        day = date.fromisoformat(written)
        usual = dated.get(day, weekly.get(day.weekday(), ()))
        dated[day] = _closing_at(usual, _clock(closes))
    for written in truth.get("closed", ()):
        dated[date.fromisoformat(written)] = ()
    away = truth.get("away", {})
    return Salon(
        name=raw["business"]["name"],
        weekly=weekly,
        dated=dated,
        durations={s["name"]: s.get("duration_minutes") for s in raw["services"]},
        team=tuple(_member(m, away.get(m["name"], ())) for m in truth.get("team", ())),
    )


def load_yaml(path: Path) -> Any:
    yaml: Any = importlib.import_module("yaml")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def keepable_salon() -> Salon:
    return salon_of(SALON_FILE, load_yaml(CASES_FILE)["truth"])


def demo_truth(case_id: str) -> Salon:
    """The demo salon, with what a booking case's own salon changes."""
    truth = load_yaml(DEMO_TRUTH_FILE)
    own = truth["cases"].get(case_id, {})
    return salon_of(DEMO_SALON_FILE, {"team": truth["team"], **own})


def about() -> dict[str, dict[str, Any]]:
    """Per keepable case, for `--compare`'s counts: the service the chat is about and
    the tools the customer's own words call for."""
    return {
        item["id"]: {
            "about": item.get("about"),
            "asks_for": item.get("asks_for", []),
        }
        for item in load_yaml(CASES_FILE)["cases"]
    }


def unkeepable_bookings(bookings: Sequence[str], salon: Salon) -> list[str]:
    """The booking rows (`service|YYYY-MM-DD HH:MM|name|phone`, `run_evals.Rows`) the
    salon cannot keep, as `service start`."""
    found: list[str] = []
    for row in bookings:
        service, start = row.split("|")[:2]
        if not salon.fits(service, datetime.fromisoformat(start)):
            found.append(f"{service} {start}")
    return found
