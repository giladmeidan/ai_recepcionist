"""A spy on the reads of a returning customer's bookings (T324, criterion 8): every
call of the core's read of the contact's upcoming bookings (at a turn's start and right
before a booking) and of the calendar read-back, counted while the real ones run. A
playground chat and a simulation chat have no contact: a test asserts both stay zero."""

from collections import Counter
from typing import Any

import pytest
from aibos_api.modules.receptionist import earlier, loop, turn


def spy_on_contact_reads(monkeypatch: pytest.MonkeyPatch) -> Counter[str]:
    """Count the reads by name; the patched functions still do the real work."""
    seen: Counter[str] = Counter()

    def counted(module: Any, name: str) -> None:
        real = getattr(module, name)

        async def spy(*args: Any, **kwargs: Any) -> Any:
            seen[name] += 1
            return await real(*args, **kwargs)

        monkeypatch.setattr(module, name, spy)

    counted(turn, "upcoming_bookings")
    counted(loop, "upcoming_bookings")
    counted(earlier, "read_back")
    return seen
