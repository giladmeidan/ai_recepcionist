"""`interview._set_aside` never aborts the turn's write (T234 fix pass, S4): an id the
salon template does not know (another template's) is dropped and counted, whatever the
turn's catalog said. Hermetic: the two reads are replaced, the writers are never
reached."""

from types import SimpleNamespace
from typing import Any

import pytest
from aibos_api.modules.brain.coverage import Status
from aibos_api.modules.onboarding import interview
from aibos_api.modules.onboarding.said import SetAside

pytestmark = pytest.mark.anyio


async def test_an_id_of_another_template_is_dropped_and_counted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = SimpleNamespace(id="toy.thing", status=Status.MISSING)

    async def covered(*args: Any, **kwargs: Any) -> Any:
        return SimpleNamespace(requirements=[other])

    async def session_of(*args: Any, **kwargs: Any) -> Any:
        return SimpleNamespace(passed=[], skipped=[])

    async def never(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the writer must not be reached")

    monkeypatch.setattr(interview, "read_coverage", covered)
    monkeypatch.setattr(interview, "get_session", session_of)
    monkeypatch.setattr(interview, "pass_requirement", never)
    monkeypatch.setattr(interview, "skip", never)
    found = interview._Done()
    turn: Any = SimpleNamespace(business_id="b", turn=1)
    item = SetAside("toy.thing", "declined", "מייל לא רוצה", False)
    kept = await interview._set_aside(None, turn, [item], found)  # type: ignore[arg-type]
    assert kept == [] and found.refused == 1
