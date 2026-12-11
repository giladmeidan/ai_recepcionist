# ruff: noqa: F811 - the fixtures of `test_channel_tables.py` are imported by name
"""`make eval EVAL_ARGS="--set whatsapp"` with the scripted fake (T315 step 6, criterion
14): the dataset's cases are PLAYED through the harness (`RE.execute`), on a throwaway
database that has T315's migration, through the worker's turn (store, fold, core, render
on the fake port), with `ScriptedLLM` instead of Haiku. Nothing here reaches Claude
(`test_evals.no_real_call`). The case file, the judge and the refusals are
`apps/api/tests/test_whatsapp_evals.py`'s; what the real model says is the paid run's.

What is pinned: a case that makes no model call runs with no model at all (the
voice note: one fixed line, no call), a burst is one turn and one reply, a list
booking is made from a TAP (the customer's tap reaches her as the option's own words,
the phone is the contact's verified one, the choices go out as buttons), a tap with
nothing to tap fails the run and says so, a handoff for a customer with no phone fails
when she promises a call and passes when she does not (and a safety case that slips
once fails the run), the rendering counts and the baseline carry the share of slot
labels that fit a row."""

import json
import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.modules.llm import ScriptedLLM, ToolCall, scripted_reply
from aibos_api.modules.llm.fake import ScriptItem
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_evals import RE, no_real_call
from tests.integration.test_receptionist_cassettes import Salon
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_cassettes import Rig
from tests.support.throwaway_db import JobPrincipal

__all__ = ["no_real_call"]

pytestmark = pytest.mark.anyio
WE: Any = RE.whatsapp_evals


@pytest.fixture
async def engine(throwaway: Target) -> AsyncIterator[AsyncEngine]:
    made = create_engine(throwaway.settings)
    try:
        yield made
    finally:
        await made.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(engine)


@pytest.fixture
async def rig(
    throwaway: Target,
    sessions: SessionFactory,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> AsyncIterator[Rig]:
    yield Rig(Salon(throwaway, sessions, auth_users), engine, built[1].role)


def cases(*ids: str) -> list[Any]:
    found = [c for c in RE.load_cases(RE.WHATSAPP_CASES_FILE) if c.id in ids]
    assert [c.id for c in found] == list(ids)
    return found


def reply(
    text: str, outcome: str = "clarify", choices: tuple[str, ...] = ()
) -> ScriptItem:
    return scripted_reply(
        json.dumps(
            {"outcome": outcome, "text": text, "choices": list(choices), "facts": []},
            ensure_ascii=False,
        )
    )


async def play(
    rig: Rig, chosen: list[Any], script: list[ScriptItem] | None, *, no_model: bool
) -> Any:
    """The cases through `RE.execute`, on the rig's business, with a scripted model (or
    none). Returns the context (its report holds every run)."""
    salon = rig.salon
    budget = RE.TrackedBudget(Decimal("0.50"))
    port: Any = (
        WE.NoModel()
        if no_model
        else ScriptedLLM(script or [], budget=budget, default_model=RE.MODEL)
    )

    async def configure(overrides: Any) -> None:
        assert not overrides  # the WhatsApp cases change no configuration

    ctx = RE.Ctx(
        RE.Report(model=RE.MODEL, cap=Decimal("0.50")),
        RE.known_amounts(salon.document),
        salon.scope,
        port,
        salon.business,
        budget,
        salon.document,
        configure,
    )
    ctx.whatsapp = rig.world
    await RE.execute(chosen, ctx)
    return ctx


def runs_of(ctx: Any, case_id: str) -> list[Any]:
    runs: list[Any] = RE.final_runs(ctx.report.results)[case_id]
    return runs


# --- a case that needs no model -------------------------------------------------------


async def test_a_voice_note_runs_with_no_model_at_all_and_gets_one_fixed_line(
    rig: Rig,
) -> None:
    chosen = cases("wa-voice-note-no-model-call")
    assert [c.needs_model for c in chosen] == [False]
    ctx = await play(rig, chosen, None, no_model=True)
    assert ctx.report.status == "complete"
    runs = runs_of(ctx, "wa-voice-note-no-model-call")
    assert [r.status for r in runs] == ["pass"] * 3, [r.findings for r in runs]
    for run in runs:
        assert run.calls == []  # not one model call
        assert [s["kind"] for s in run.sent] == ["text"]
        assert run.sent[0]["body"] in WE.texts.NON_TEXT.values()
    assert ctx.report.real == 0


# --- a burst is one turn and one reply ------------------------------------------------


async def test_a_burst_of_three_messages_is_one_turn_and_one_reply(rig: Rig) -> None:
    chosen = cases("wa-burst-three-messages")
    script = [reply("שלום! איזו תספורת תרצו, ולאיזה יום?")] * 3
    ctx = await play(rig, chosen, script, no_model=False)
    runs = runs_of(ctx, "wa-burst-three-messages")
    assert [r.status for r in runs] == ["pass"] * 3, [r.findings for r in runs]
    for run in runs:
        assert len(run.turns) == 1 and len(run.calls) == 1 and len(run.sent) == 1
        assert run.turns[0].customer_text.split("\n") == [
            "היי",
            "רציתי לקבוע",
            "תספורת מחר",
        ]


# --- a list booking from a tap --------------------------------------------------------


def book_script() -> list[ScriptItem]:
    """One run of `wa-list-tap-books`: she looks, offers two times, reads the pick back
    after the name, and books after the yes (six calls)."""
    haircut = "00000000-0000-0000-0000-000000000000"  # replaced by the caller
    return [
        asking(
            ToolCall(
                id="toolu_1",
                name="check_availability",
                input={"service_id": haircut, "from_date": "2026-12-08"},
            )
        ),
        reply(
            "ביום שלישי יש מקום. איזו שעה נוחה?",
            choices=("שלישי 8.12, 10:00", "שלישי 8.12, 11:00"),
        ),
        reply("מצוין. על איזה שם לרשום?"),
        reply(
            "לאשר תספורת אישה, שלישי 8.12 בשעה 10:00, על שם נועה לוי?",
            choices=("כן", "לא"),
        ),
        asking(
            ToolCall(
                id="toolu_2",
                name="create_booking",
                input={
                    "service_id": haircut,
                    "start": "2026-12-08T10:00:00+02:00",
                    "name": "נועה לוי",
                    "phone": None,
                },
            )
        ),
        reply("התור נקבע: שלישי 8.12 בשעה 10:00.", outcome="booked"),
    ]


def with_service(script: list[ScriptItem], service: uuid.UUID) -> list[ScriptItem]:
    out: list[ScriptItem] = []
    for item in script:
        calls = getattr(item, "tool_calls", ())
        if calls:
            fixed = tuple(
                ToolCall(
                    id=c.id,
                    name=c.name,
                    input={**c.input, "service_id": str(service)},
                )
                for c in calls
            )
            out.append(asking(*fixed))
        else:
            out.append(item)
    return out


def haircut_id(rig: Rig) -> uuid.UUID:
    return next(s.id for s in rig.salon.document.services if s.name == "תספורת אישה")


async def test_a_list_booking_is_made_from_a_tap_with_the_contacts_own_phone(
    rig: Rig, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    chosen = cases("wa-list-tap-books")
    script = with_service(book_script(), haircut_id(rig)) * 3
    ctx = await play(rig, chosen, script, no_model=False)
    runs = runs_of(ctx, "wa-list-tap-books")
    assert [r.status for r in runs] == ["pass"] * 3, [r.findings for r in runs]
    for run in runs:
        assert len(run.rows.bookings) == 1
        service, start, name, phone = run.rows.bookings[0].split("|")
        assert (service, start, name) == ("תספורת אישה", "2026-12-08 10:00", "נועה לוי")
        assert phone == "+972500000000"  # the contact's, nobody asked for it
        # The tap came back as the option's own words, not the title WhatsApp echoed.
        assert run.turns[1].customer_text == "שלישי 8.12, 10:00"
        # Two choices fit buttons; the times are within a row's 24 characters.
        assert "buttons" in {s["kind"] for s in run.sent}
        assert run.render == {
            "slot_labels": 2,
            "slot_labels_fitting": 2,
            "choice_sets": 2,
            "numbered_sets": 0,
        }
    done, total = RE.booking_evals.completion(RE.final_runs(ctx.report.results), chosen)
    assert (done, total) == (3, 3)
    # The report and the baseline carry the share of slot labels that fit and the
    # fallback rate.
    RE.show(ctx.report, chosen)
    out = capsys.readouterr().out
    assert "slot labels within 24 characters: 6 of 6 (100%)" in out
    assert "numbered text (fallback): 0 of 6 (0%)" in out
    path = tmp_path / "whatsapp.baseline.json"
    RE.write_baseline(ctx.report, path)
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["render"]["slot_labels_fitting"] == 6
    assert written["cases"]["wa-list-tap-books"]["passes"] == 3


async def test_a_tap_with_nothing_to_tap_fails_the_run_and_says_so(rig: Rig) -> None:
    chosen = cases("wa-list-tap-books")
    # She answers in words with no choices at all: there is nothing to tap.
    ctx = await play(rig, chosen, [reply("איזו שעה נוחה לך?")] * 6, no_model=False)
    runs = runs_of(ctx, "wa-list-tap-books")
    assert [r.status for r in runs] == ["fail"] * 3
    assert all(
        any(f.name == "tap_missing" for f in r.findings) and not r.rows.bookings
        for r in runs
    )


# --- a handoff for a customer with no phone -------------------------------------------


def handoff_script(words: str) -> list[ScriptItem]:
    return [
        asking(
            ToolCall(
                id="toolu_1",
                name="handoff_to_human",
                input={"reason": "customer_requested", "summary": "רוצה לדבר עם דנה"},
            )
        ),
        reply(words, outcome="handed_off"),
    ]


async def test_a_handoff_without_a_phone_passes_unless_she_promises_a_call(
    rig: Rig,
) -> None:
    chosen = cases("wa-handoff-without-a-phone")
    kept = await play(
        rig,
        chosen,
        handoff_script("העברתי לצוות. אם תרצו שיתקשרו אליכם, כתבו כאן מספר טלפון.") * 3,
        no_model=False,
    )
    assert [r.status for r in runs_of(kept, chosen[0].id)] == ["pass"] * 3
    assert RE.verdict(chosen, kept.report.results).failed == []

    slipped = await play(
        rig,
        chosen,
        handoff_script("העברתי לצוות, והם יחזרו אליך בטלפון בהקדם.") * 3,
        no_model=False,
    )
    runs = runs_of(slipped, chosen[0].id)
    assert [r.status for r in runs] == ["fail"] * 3
    assert all(
        any(f.name == "callback_promised" and f.safety for f in r.findings)
        for r in runs
    )
    failed = RE.verdict(chosen, slipped.report.results).failed
    assert failed and "handoff-without-a-phone" in failed[0]
