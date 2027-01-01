"""The name of a run, and the one place that makes a run's scenarios again (T369,
ADR-036). A FULL run is named after the generator; a SHORT one also says so.

A SHORT RUN SAYS SO IN ITS GENERATOR VERSION, `<generator>-short-v<base>`: `base` is the
published version its draft is compared with. Versions are immutable, so the run's
snapshot, its clock and the base make the same scenarios every time, as for a full run,
and no column is needed. `scenarios_of_run` reads that name for the job, for the screen
and for the publish gate, so the three cannot differ. A name this code does not know
makes no scenarios: a worker that is older refuses a short run, it never plays it as a
full one.

WHO WORKS WHEN is the diary's, and may change after the run started. So the bookings
that were chosen by it (T385, `scenarios.TeamPicks`) are in the name too, after the
base: `-<code><code>..`, six characters each (a day from the clock's, a minute of the
day, a service's place, in base 36). Without them the run chose by the opening hours.
A FULL RUN has one booking, and when the team's hours chose it (T387) its name is
`<generator>-team-<code>`. Neither form is ever read as the other.

WHAT A NAME IS WORTH. An owner may insert a run row, so a name is only a claim: the
gate asks again whether the change is small against the base that counts NOW, and
whether a full run's booking is one the draft offers (`service.RunsReader`)."""

import re
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.simulation.scenarios import (
    GENERATOR_VERSION,
    FrozenPicks,
    Place,
    Scenario,
    generate,
    generate_short,
)
from aibos_api.modules.simulation.small import NotSmall, small_change
from aibos_api.modules.snapshots.document import SnapshotDocument

__all__ = [
    "SHORT_MARK",
    "SHORT_PREFIX",
    "TEAM_PREFIX",
    "base_id",
    "base_version_of",
    "full_generator",
    "is_full_name",
    "scenarios_of_run",
    "short_generator",
]

# No run whose name holds this is ever a full one, whatever else the name says.
SHORT_MARK: Final = "-short-"
SHORT_PREFIX: Final = f"{GENERATOR_VERSION}{SHORT_MARK}v"
_SHORT = re.compile(
    re.escape(SHORT_PREFIX) + r"([1-9][0-9]{0,8})(?:-((?:[0-9a-z]{6}){1,4}))?"
)
TEAM_PREFIX: Final = f"{GENERATOR_VERSION}-team-"
_TEAM = re.compile(re.escape(TEAM_PREFIX) + r"([0-9a-z]{6})")
_DIGITS: Final = "0123456789abcdefghijklmnopqrstuvwxyz"


def _base36(number: int, width: int) -> str:
    made = ""
    for _ in range(width):
        number, digit = divmod(number, 36)
        made = _DIGITS[digit] + made
    if number:
        raise ValueError("the number does not fit in the run's name")
    return made


def _codes(places: Sequence[Place]) -> str:
    return "".join(
        _base36(days, 1) + _base36(minute, 3) + _base36(service, 2)
        for service, days, minute in places
    )


def _places(codes: str) -> list[Place]:
    return [
        (int(c[4:], 36), int(c[0], 36), int(c[1:4], 36))
        for c in (codes[n : n + 6] for n in range(0, len(codes), 6))
    ]


def short_generator(base_version: int, places: Sequence[Place] = ()) -> str:
    """The name of a short run. `places`: the bookings chosen by the team's hours, at
    most one for each of a small change's entries and the usual one."""
    codes = _codes(places)
    return f"{SHORT_PREFIX}{base_version}" + (f"-{codes}" if codes else "")


def full_generator(places: Sequence[Place] = ()) -> str:
    """The name of a full run. `places`: its one booking, when the team's hours chose
    it."""
    if len(places) > 1:
        raise ValueError("a full run has one booking")
    return f"{TEAM_PREFIX}{_codes(places)}" if places else GENERATOR_VERSION


def _full_places(generator_version: str) -> list[Place] | None:
    """What a full run's name holds, or None: not a full run of this code."""
    if generator_version == GENERATOR_VERSION:
        return []
    found = _TEAM.fullmatch(generator_version)
    return None if found is None else _places(found[1])


def is_full_name(generator_version: str) -> bool:
    return _full_places(generator_version) is not None


def base_version_of(generator_version: str) -> int | None:
    """The base of a short run of this code's generator, or None: another run."""
    found = _SHORT.fullmatch(generator_version)
    return None if found is None else int(found[1])


async def base_id(
    session: AsyncSession, business_id: uuid.UUID, version: int
) -> uuid.UUID | None:
    """The snapshot row of a published version, in the caller's session (a member's or
    the job principal's: Row-Level Security applies)."""
    found: uuid.UUID | None = (
        await session.execute(
            text(
                "select id from public.snapshots "
                "where business_id = :b and version = :v"
            ),
            {"b": business_id, "v": version},
        )
    ).scalar_one_or_none()
    return found


def scenarios_of_run(
    generator_version: str,
    document: SnapshotDocument,
    clock_at: datetime,
    base: SnapshotDocument | None = None,
) -> list[Scenario] | None:
    """The scenarios a run of this name plays, or None when this code cannot make them
    (another generator, no base, or a change that is not small). `base` is the document
    of `base_version_of(generator_version)`; a full run needs none."""
    booked = _full_places(generator_version)
    if booked is not None:
        if not booked:
            return generate(document, clock_at)
        picks = FrozenPicks(booked, document, clock_at)
        whole = generate(document, clock_at, picks=picks)
        return whole if picks.kept else None
    found = _SHORT.fullmatch(generator_version)
    if found is None or base is None:
        return None
    change = small_change(base, document)
    if isinstance(change, NotSmall):
        return None
    places = _places(found[2] or "")
    if not places:
        return generate_short(base, document, change, clock_at)
    picks = FrozenPicks(places, document, clock_at)
    made = generate_short(base, document, change, clock_at, picks)
    return made if picks.kept else None
