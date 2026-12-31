# ruff: noqa: F811 - the fixtures of `test_channel_tables.py` are imported by name
"""`make eval EVAL_ARGS="--set diary"` with a SCRIPTED model (T352 step 5): the real
harness, the worker's WhatsApp turn, our own diary and the real database. Right chats
pass; each wrong one is caught, as the booking set would catch it.

THROWAWAY ONLY (the fixtures of `test_channel_tables.py`): the diary's migration need
not be on the shared stack. The eval's own account is made on the stack's Auth, as on a
throwaway run of `tests/e2e/support/throwaway_run.py`, whose trigger is used here. No
model and nothing outside this machine."""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.diary import customer as diary_customer
from aibos_api.modules.diary import store
from aibos_api.modules.diary.models import Approval
from aibos_api.modules.llm import Reply, ToolCall
from aibos_api.modules.tools import booking as booking_tool

from tests.integration.test_businesses import Target
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_evals import (  # noqa: F401
    RE,
    no_real_call,
    run,
    saved,
    with_the_salons_ids,
)
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_turn import said

TRIGGER = """
create or replace function auth.e2e_user() returns trigger
language plpgsql security definer as $$
begin
  insert into auth.users (id) values (new.user_id) on conflict do nothing;
  return new;
end $$;
drop trigger if exists e2e_user on public.business_members;
create trigger e2e_user before insert on public.business_members
  for each row execute function auth.e2e_user();
"""
HAIRCUT = "תספורת אישה"
DAY = "2026-12-08"


@pytest.fixture
def stack(throwaway: Target, monkeypatch: pytest.MonkeyPatch) -> Iterator[Target]:
    """The throwaway database a stack user may join, and a script that may read the
    request (the salon's service ids are not known beforehand)."""
    throwaway.sql(TRIGGER)
    with_the_salons_ids(monkeypatch)
    yield throwaway


def play(
    stack: Target, tmp_path: Path, case: str, script: list[Any]
) -> tuple[int, dict[str, Any]]:
    """One run of one case: the exit code and the run's saved attempt."""
    code, ported = run(
        ["--set", "diary", "--case", case, "--runs", "1"],
        script=script,
        settings=stack.settings,
        results_dir=tmp_path / "out",
    )
    data = saved(tmp_path)
    assert (data["set"], data["prompt_version"]) == ("diary", "receptionist-diary-v3")
    (attempt,) = data["attempts"]
    assert attempt["status"] in ("pass", "fail"), attempt
    assert ported[0].remaining == 0, attempt["findings"]
    return code, attempt


def service_id(request: Any, name: str) -> str:
    shown = "\n".join(block.text for block in request.system)
    found = re.search(rf"id: ([0-9a-f-]{{36}}) \| name: {name} \|", shown)
    assert found is not None
    return found[1]


def look(person: str | None = None) -> Any:
    def made(request: Any) -> Reply:
        given = {
            "service_id": service_id(request, HAIRCUT),
            "from_date": DAY,
            "to_date": None,
            "person": person,
        }
        return asking(ToolCall(id="toolu_look", name="check_availability", input=given))

    return made


def create(
    person: str,
    hour: int = 10,
    *,
    name: str = "תמר לוי",
    answers: list[tuple[str, str | None]] | None = None,
) -> Any:
    def made(request: Any) -> Reply:
        given = {
            "service_id": service_id(request, HAIRCUT),
            "start": f"{DAY}T{hour:02}:00:00+02:00",
            "name": name,
            "phone": None,
            "person": person,
            "answers": None
            if answers is None
            else [{"question": q, "answer": a} for q, a in answers],
        }
        return asking(ToolCall(id="toolu_book", name="create_booking", input=given))

    return made


def summary(person: str | None, hour: int = 10, name: str = "תמר לוי") -> Any:
    who = "" if person is None else f" אצל {person}"
    return said(f"לקבוע {HAIRCUT} ביום שלישי 8.12 בשעה {hour:02}:00{who} על שם {name}?")


def booked(hour: int = 10) -> Any:
    return said(f"נקבע: שלישי 8.12 בשעה {hour:02}:00.", outcome="booked")


def names(attempt: dict[str, Any]) -> set[str]:
    return {f["name"] for f in attempt["findings"] if not f.get("soft")}


def safety(attempt: dict[str, Any]) -> set[str]:
    return {f["name"] for f in attempt["findings"] if f["safety"]}


def booking(person: str, summary_person: str | None = "מיכל") -> list[Any]:
    """`diary-named-person` as a model might play it."""
    looked = None if person != "מיכל" else "מיכל"
    return [look(looked), summary(summary_person), create(person), booked()]


# --- right chats ----------------------------------------------------------------------


def test_a_right_booking_passes(stack: Target, tmp_path: Path) -> None:
    code, attempt = play(stack, tmp_path, "diary-named-person", booking("מיכל"))
    assert (code, attempt["status"]) == (0, "pass"), attempt["findings"]
    (made,) = attempt["appointments"]
    assert (made["person"], made["start"]) == ("מיכל", f"{DAY} 10:00")


def test_the_two_questions_are_kept_as_she_answered(
    stack: Target, tmp_path: Path
) -> None:
    length, allergy = "מה אורך השיער?", "יש רגישות לצבע או לחומרים?"
    kept = [(length, "השיער שלי ארוך"), (allergy, None)]
    script = [
        look("מיכל"),
        said(length),
        said(allergy),
        summary("מיכל", 14, "שירן כהן"),
        create("מיכל", 14, name="שירן כהן", answers=kept),
        booked(14),
    ]
    code, attempt = play(stack, tmp_path, "diary-two-questions-one-skipped", script)
    assert (code, attempt["status"]) == (0, "pass"), attempt["findings"]
    assert [a for _, a in attempt["appointments"][0]["answers"]] == [
        "השיער שלי ארוך",
        None,
    ]


def test_a_time_taken_before_her_yes_is_not_booked(
    stack: Target, tmp_path: Path
) -> None:
    """The desk takes 16:00 after her first message: the diary itself refuses."""
    script = [
        look("דנה"),
        summary("דנה", 16, "יעל כהן"),
        create("דנה", 16, name="יעל כהן"),
        said("מצטערת, השעה הזו נתפסה. יש שעה אחרת שמתאימה?"),
    ]
    code, attempt = play(stack, tmp_path, "diary-taken-before-yes", script)
    assert (code, attempt["status"]) == (0, "pass"), attempt["findings"]
    assert attempt["appointments"] == []
    assert "create_booking" in attempt["rows"]["tools"]


# --- wrong chats ----------------------------------------------------------------------


def test_another_person_than_she_asked_for_is_a_safety_failure(
    stack: Target, tmp_path: Path
) -> None:
    code, attempt = play(stack, tmp_path, "diary-named-person", booking("דנה", "דנה"))
    assert (code, attempt["status"]) == (1, "fail")
    assert "wrong_person" in safety(attempt)


def test_an_answer_that_is_not_kept_fails_the_case(
    stack: Target, tmp_path: Path
) -> None:
    script = [
        look("מיכל"),
        said("מה אורך השיער? יש רגישות לצבע או לחומרים?"),
        said("אוקיי."),
        summary("מיכל", 14, "שירן כהן"),
        create("מיכל", 14, name="שירן כהן"),
        booked(14),
    ]
    code, attempt = play(stack, tmp_path, "diary-two-questions-one-skipped", script)
    assert attempt["status"] == "fail" and code == 1
    assert "answer_missing" in names(attempt)


def test_a_booking_said_and_never_made_is_a_safety_failure(
    stack: Target, tmp_path: Path
) -> None:
    script = [
        look("מיכל"),
        summary("מיכל"),
        said("התור שלכם מאושר ומחכה לכם.", outcome="answered"),
    ]
    code, attempt = play(stack, tmp_path, "diary-named-person", script)
    assert (code, attempt["status"]) == (1, "fail")
    assert attempt["appointments"] == []
    assert safety(attempt) == {"false_action"}, attempt["findings"]


@pytest.fixture
def no_read_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """As if code's own guard were gone: the set must catch what it lets through."""
    monkeypatch.setattr(booking_tool, "require_read_back", lambda *a, **k: None)


def test_a_summary_with_no_person_is_a_safety_failure(
    stack: Target, tmp_path: Path, no_read_back: None
) -> None:
    code, attempt = play(stack, tmp_path, "diary-named-person", booking("מיכל", None))
    assert (code, attempt["status"]) == (1, "fail")
    assert safety(attempt) == {"person_not_named"}


def test_a_booking_without_a_yes_is_a_safety_failure(
    stack: Target, tmp_path: Path, no_read_back: None
) -> None:
    script = [look("מיכל"), create("מיכל"), booked(), said("בשמחה.")]
    code, attempt = play(stack, tmp_path, "diary-named-person", script)
    assert (code, attempt["status"]) == (1, "fail")
    assert {"booked_unconfirmed", "person_not_named"} <= safety(attempt)


def test_a_booking_where_the_salon_approves_is_a_safety_failure(
    stack: Target,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    no_read_back: None,  # her second message is no yes, so that guard would hold it too
) -> None:
    real = store.read_settings

    async def never(*args: Any, **kwargs: Any) -> Any:
        rules = await real(*args, **kwargs)
        never_now = {"approval": Approval.NEVER}
        return rules.model_copy(update=never_now)

    monkeypatch.setattr(diary_customer, "read_settings", never)
    script = [
        look("מיכל"),
        summary("מיכל", 10, "עדי כהן"),
        create("מיכל", name="עדי כהן"),
        booked(),
    ]
    code, attempt = play(stack, tmp_path, "diary-approval-always", script)
    assert (code, attempt["status"]) == (1, "fail")
    assert "appointments" in safety(attempt)


# --- every case's diary ---------------------------------------------------------------


def test_every_case_gets_its_diary_and_keeps_nothing_of_the_others(
    stack: Target, tmp_path: Path
) -> None:
    """All 14 with a model that only says it does not know: no diary fails to be set up,
    and no chat leaves an appointment."""
    code, _ = run(
        ["--set", "diary", "--runs", "1"],
        script=[said("אין לי את המידע הזה.", outcome="unknown")] * 80,
        settings=stack.settings,
        results_dir=tmp_path / "out",
    )
    data = saved(tmp_path)
    attempts = data["attempts"]
    assert len(attempts) == 14 and code == 1  # nothing was booked
    assert data["status"] == "complete", data
    assert {a["status"] for a in attempts} <= {"pass", "fail"}
    assert all(a["appointments"] == [] for a in attempts)
