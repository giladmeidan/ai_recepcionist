"""The short test of a small change (T369, ADR-036): how a run says it is one, and the
one place that makes a run's scenarios again.

A SHORT RUN SAYS SO IN ITS GENERATOR VERSION, `<generator>-short-v<base>`: `base` is the
published version its draft is compared with. Versions are immutable, so the run's
snapshot, its clock and the base make the same scenarios every time, as for a full run,
and no column is needed. `scenarios_of_run` reads that name for the job, for the screen
and for the publish gate, so the three cannot differ. A name this code does not know
makes no scenarios: a worker that is older refuses a short run, it never plays it as a
full one.

WHAT A NAME IS WORTH. An owner may insert a run row, so a name is only a claim: the
gate asks again whether the change is small against the base that counts NOW
(`service.RunsReader`)."""

import re
import uuid
from datetime import datetime
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.simulation.scenarios import (
    GENERATOR_VERSION,
    Scenario,
    generate,
    generate_short,
)
from aibos_api.modules.simulation.small import NotSmall, small_change
from aibos_api.modules.snapshots.document import SnapshotDocument

__all__ = [
    "SHORT_MARK",
    "SHORT_PREFIX",
    "base_id",
    "base_version_of",
    "scenarios_of_run",
    "short_generator",
]

# No run whose name holds this is ever a full one, whatever else the name says.
SHORT_MARK: Final = "-short-"
SHORT_PREFIX: Final = f"{GENERATOR_VERSION}{SHORT_MARK}v"
_SHORT = re.compile(re.escape(SHORT_PREFIX) + r"([1-9][0-9]{0,8})")


def short_generator(base_version: int) -> str:
    return f"{SHORT_PREFIX}{base_version}"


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
    if generator_version == GENERATOR_VERSION:
        return generate(document, clock_at)
    if base_version_of(generator_version) is None or base is None:
        return None
    change = small_change(base, document)
    if isinstance(change, NotSmall):
        return None
    return generate_short(base, document, change, clock_at)
