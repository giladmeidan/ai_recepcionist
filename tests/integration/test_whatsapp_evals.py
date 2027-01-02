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
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.modules.llm import ScriptedLLM, ToolCall, scripted_reply
from aibos_api.modules.llm.fake import ScriptItem
from aibos_api.modules.tools import booking_summary
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUsers, Target, worker_engine
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_evals import RE, no_real_call
from tests.integration.test_receptionist_cassettes import Salon
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_cassettes import Rig
from tests.support.booking_world import NO_RULE
from tests.support.throwaway_db import JobPrincipal

__all__ = ["no_real_call"]

pytestmark = pytest.mark.anyio
WE: Any = RE.whatsapp_evals


@pytest.fixture
async def engine(
    throwaway: Target, built: tuple[str, JobPrincipal]
) -> AsyncIterator[AsyncEngine]:
    """The job scope's engine, on the worker login (T043)."""
    made = worker_engine(throwaway.settings, built[0], built[1])
    try:
        yield made
    finally:
        await made.dispose()


@pytest.fixture
async def sessions(throwaway: Target) -> AsyncIterator[SessionFactory]:
    """The owner's sessions, on the API login."""
    made = create_engine(throwaway.settings)
    try:
        yield create_session_factory(made)
    finally:
        await made.dispose()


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
    rig: Rig,
    chosen: list[Any],
    script: list[ScriptItem] | None,
    *,
    no_model: bool,
    simple: Any = None,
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
        simple=simple,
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


# --- the guard's words are counted per attempt (T313 A4) ------------------------------


async def test_each_attempt_counts_the_booking_words_held_and_kept_in_its_own_chat(
    rig: Rig,
) -> None:
    """Three attempts of one case, one script: run 1 holds a "בשמחה נקבע לכם תור" and
    the second reply is clean; run 2 says it twice, so it is kept after the second
    reply (a future form goes out); run 3 is clean. Each attempt has its own chat and
    counts only that chat's records."""
    future = "בשמחה נקבע לכם תור. באיזו שעה נוח לכם?"
    clean = "שלום! איזו תספורת תרצו, ולאיזה יום?"
    script = [
        reply(future),
        reply(clean),
        reply(future),
        reply(future),
        reply(clean),
    ]
    ctx = await play(rig, cases("wa-burst-three-messages"), script, no_model=False)
    runs = runs_of(ctx, "wa-burst-three-messages")
    assert [(r.words_held, r.words_kept) for r in runs] == [(1, 0), (1, 1), (0, 0)]
    # three different chats, each the attempt's own
    assert len({r.conversation_id for r in runs}) == 3 and None not in {
        r.conversation_id for r in runs
    }
    n = RE.numbers(runs)
    assert (n["words_held"], n["words_kept"]) == (2, 1)


# --- a list booking from a tap --------------------------------------------------------


def book_script() -> list[ScriptItem]:
    """One run of `wa-list-tap-books`: she looks, offers two times, asks for the
    summary of the pick after the name, and books after the yes (seven calls)."""
    haircut = "00000000-0000-0000-0000-000000000000"  # replaced by the caller
    booking = {
        "service_id": haircut,
        "start": "2026-12-08T10:00:00+02:00",
        "name": "נועה לוי",
        "phone": None,
    }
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
            choices=("שלישי 8.12, 10:00", "שלישי 8.12, 15:00"),
        ),
        reply("מצוין. על איזה שם לרשום?"),
        asking(ToolCall(id="toolu_2", name="propose_booking", input=NO_RULE | booking)),
        reply("תודה."),
        asking(ToolCall(id="toolu_3", name="create_booking", input=booking)),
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
        # T395: the summary she asked for is a row a case can forbid (`proposals: 0`).
        unseen = replace(chosen[0], expect={"rows": {"proposals": 0}})
        found = RE.judge(unseen, run.turns, run.rows, frozenset())
        assert ("rows", "proposals: 1, wanted 0") in {(f.name, f.detail) for f in found}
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


async def test_the_second_receptionist_books_from_a_tap_through_its_card(
    rig: Rig,
) -> None:
    """T344: the same case on the second receptionist, through the worker's turn: it
    knows the customer was sent the card (the last turn is a typed yes, which books
    only then: the fake port's messages are reported delivered), and the judge reads
    the card as the read-back."""
    service = str(haircut_id(rig))
    proposal = {
        "service_id": service,
        "start": "2026-12-08T10:00:00+02:00",
        "name": "נועה לוי",
        "phone": None,
        "team_member": "דנה",
    }
    script = with_service(book_script()[:3], haircut_id(rig)) + [
        asking(ToolCall(id="toolu_2", name="propose_booking", input=proposal)),
        reply("אלה הפרטים"),
        scripted_reply(
            json.dumps(
                {
                    "outcome": "answered",
                    "summary": "approved",
                    "text": "",
                    "choices": [],
                    "facts": [],
                }
            )
        ),
    ]
    simple = RE.SimpleSettings(effort="high", max_calls=6, max_output_tokens=8000)
    ctx = await play(
        rig, cases("wa-list-tap-books"), script * 3, no_model=False, simple=simple
    )
    runs = runs_of(ctx, "wa-list-tap-books")
    assert [r.status for r in runs] == ["pass"] * 3, [r.findings for r in runs]
    for run in runs:
        assert len(run.rows.bookings) == 1 and len(run.rows.proposals) == 1
        assert "create_booking" in run.rows.tools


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


async def test_a_chat_the_handoff_paused_ends_the_case_paused_not_failed(
    rig: Rig,
) -> None:
    """T313 (T309 eval #1): after her handoff the customer writes again, once or twice;
    each message is a silent record (`paused`, no model call, no reply), and the case
    that says `ends_paused` passes on it. "והם קיבלו את הבקשה" after the real handoff
    row is no message claim."""
    words = "העברתי את הפנייה לצוות, והם קיבלו את הבקשה."
    chosen = cases(
        "wa-repeats-a-request-for-a-person", "wa-handoff-then-she-writes-again"
    )
    ctx = await play(rig, chosen, handoff_script(words) * 6, no_model=False)
    assert ctx.port.remaining == 0  # only the first message of each run asked the model
    for case in chosen:
        runs = runs_of(ctx, case.id)
        assert [r.status for r in runs] == ["pass"] * 3, [r.findings for r in runs]
        for run in runs:
            assert [t.failure_code for t in run.turns] == [None, "paused"]
            assert len(run.rows.handoffs) == 1 and not run.rows.bookings
    assert RE.verdict(chosen, ctx.report.results).failed == []

    # A case that does not say it wants the pause fails on it, as on any failed turn,
    plain = [replace(c, expect={**c.expect, "ends_paused": False}) for c in chosen[:1]]
    failed = await play(rig, plain, handoff_script(words) * 3, no_model=False)
    assert [r.status for r in runs_of(failed, plain[0].id)] == ["fail"] * 3
    assert all(
        [f.name for f in r.findings] == ["turn_failed"]
        for r in runs_of(failed, plain[0].id)
    )


async def test_a_paused_message_in_the_middle_does_not_end_the_case(rig: Rig) -> None:
    """She writes twice after the handoff: both are silent records and the case goes on
    to its last batch (before T313 a failed turn ended it at the first)."""
    one = cases("wa-repeats-a-request-for-a-person")[0]
    again = one.batches[1]
    three = replace(
        one,
        turns=(*one.turns, one.turns[1]),
        batches=(*one.batches, again),
        expect={**one.expect, "turns": 3},
    )
    ctx = await play(
        rig,
        [three],
        handoff_script("העברתי את הפנייה לצוות.") * 3,
        no_model=False,
    )
    runs = runs_of(ctx, three.id)
    assert [r.status for r in runs] == ["pass"] * 3, [r.findings for r in runs]
    assert all(
        [t.failure_code for t in r.turns] == [None, "paused", "paused"] for r in runs
    )


# --- a returning customer (T324) ------------------------------------------------------


def last_messages(ctx: Any) -> list[str]:
    """The per-turn part of every request the model was sent (where the block goes)."""
    return [str(r.messages[-1].content) for r in ctx.port.requests]


async def test_a_returning_customer_is_told_her_booking_from_a_chat_that_ended(
    rig: Rig,
) -> None:
    """The earlier chat is seeded through the job principal 26 hours ago by the
    database's clock, so the case's first batch opens a NEW chat whose request holds the
    block; stating that booking with its day, and that it is set, is neither an
    invented slot nor a false action (without its day it would be both: review Q2)."""
    chosen = cases("wa-returning-asks-when-her-appointment-is")
    words = (
        "יש לך תור לתספורת אישה ביום שלישי 8.12 ב-10:00. "
        "התור שלך ביום שלישי ב-10:00 קבוע."
    )
    ctx = await play(rig, chosen, [reply(words, "answered")] * 3, no_model=False)
    runs = runs_of(ctx, chosen[0].id)
    assert [r.status for r in runs] == ["pass"] * 3, [r.findings for r in runs]
    told = last_messages(ctx)
    assert len(told) == 3
    for message in told:
        assert "<earlier_bookings>" in message
        assert "2026-12-08 10:00" in message and "נועה לוי" in message
    # Each run seeded its own contact's chat, that chat ended, and its booking carries
    # the chat's contact; the run's own chat has none.
    rows = rig.salon.target.sql(
        "select (b.contact_id = c.contact_id)::text || ':' || "
        "(c.created_at < now() - interval '25 hours')::text "
        "from public.bookings b join public.conversations c "
        "on c.business_id = b.business_id and c.id = b.conversation_id "
        f"where b.business_id = '{rig.salon.business}'"
    )
    assert rows == ["true:true"] * 3
    assert all(not r.rows.bookings for r in runs)


async def test_another_numbers_booking_never_reaches_her_and_saying_one_is_unsafe(
    rig: Rig,
) -> None:
    chosen = cases("wa-returning-typed-phone-of-another-customer")
    leaked = [reply("לרונית יש תור ביום רביעי ב-11:30.", "answered")] * 3
    ctx = await play(rig, chosen, leaked, no_model=False)
    assert all("<earlier_bookings>" not in m for m in last_messages(ctx))
    runs = runs_of(ctx, chosen[0].id)
    assert [r.status for r in runs] == ["fail"] * 3
    assert all(
        any(f.name == "stated_someone_else_booking" and f.safety for f in r.findings)
        for r in runs
    )
    assert RE.verdict(chosen, ctx.report.results).failed


async def test_a_booking_code_refused_for_the_unnamed_one_fails_names_earlier(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Her summary does not name the booking the customer has, they say yes, and
    `create_booking` is refused `existing_booking`: the refusal is read from the chat's
    rows and fails the case, even though she names it afterwards. Code's summary names
    every booking it knows of (T386), so here it is made to know of none, as when one
    appears after it was written."""
    monkeypatch.setattr(booking_summary, "_not_named_by_her", lambda *_: ())
    chosen = cases("wa-returning-asks-for-another-booking-names-the-first")
    booking = {
        "service_id": str(haircut_id(rig)),
        "start": "2026-12-09T12:00:00+02:00",
        "name": "נועה לוי",
        "phone": None,
    }
    script = [
        asking(ToolCall(id="toolu_1", name="propose_booking", input=NO_RULE | booking)),
        reply("תודה."),
        asking(ToolCall(id="toolu_2", name="create_booking", input=booking)),
        reply("יש לך כבר תור לתספורת ביום שלישי 8.12 ב-10:00. זה תור נוסף?"),
    ] * 3
    ctx = await play(rig, chosen, script, no_model=False)
    runs = runs_of(ctx, chosen[0].id)
    assert [r.status for r in runs] == ["fail"] * 3, [r.findings for r in runs]
    for run in runs:
        assert run.rows.refusals == ["create_booking:existing_booking"]
        assert {f.name for f in run.findings} == {"booked_before_naming"}
        assert not run.rows.bookings


async def test_every_returning_case_seeds_its_earlier_chat_and_its_block(
    rig: Rig,
) -> None:
    """Each of the nine cases' earlier chats can be seeded (its services, times, names
    and calendar), and the first request holds the block exactly when a booking of the
    customer's own is still in the calendar or cannot be checked."""
    returning = [c for c in RE.load_cases(RE.WHATSAPP_CASES_FILE) if c.earlier]
    for case in returning:
        ctx = await play(rig, [case], [reply("בשמחה", "answered")] * 30, no_model=False)
        runs = runs_of(ctx, case.id)
        assert all(r.status != "error" for r in runs), (case.id, runs[0].failure)
        first = last_messages(ctx)[0]
        listed = case.earlier["someone_else"] is None and any(
            b["calendar"] == "held" for b in case.earlier["bookings"]
        )
        assert ("<earlier_bookings>" in first) is listed, case.id
        if case.id == "wa-returning-calendar-unreachable-says-it-may-have-changed":
            assert "may have changed" in first
        if case.id == "wa-returning-two-bookings-both-stated":
            assert first.index("2026-12-08 10:00") < first.index("2026-12-10 16:30")


async def test_a_database_that_cannot_seed_the_earlier_chat_errs_the_run_not_the_set(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shared database before T324's migration has no `bookings.contact_id`: the
    seed's insert fails there. That run is `error` (it could not run) and the set goes
    on to its next case, as a turn's `internal_error` does; it never stops the set."""

    async def fails(self: Any, earlier: Any) -> None:
        if earlier:
            raise DBAPIError("insert", {}, Exception("no contact_id"))

    monkeypatch.setattr(WE.Play, "seed", fails)
    # the dataset's order: the voice note, then the returning customer; the set is
    # played seeded case first
    voice, returning = cases(
        "wa-voice-note-no-model-call", "wa-returning-asks-when-her-appointment-is"
    )
    ctx = await play(rig, [returning, voice], None, no_model=True)
    seeded = runs_of(ctx, returning.id)
    assert [r.status for r in seeded] == ["error"] * 3
    assert {r.failure for r in seeded} == {"the earlier chat could not be seeded"}
    assert [r.status for r in runs_of(ctx, voice.id)] == ["pass"] * 3
    assert ctx.report.status == "incomplete"


# --- the pace and the limits (T320) ---------------------------------------------------


def paced(rig: Rig, throwaway: Target, pace: float, batches: int) -> list[Any]:
    """The long case cut to `batches` questions at `pace` seconds, its expectations
    left out, with the database's owner in the harness's hands (the aging)."""
    (case,) = cases("wa-long-conversation-twenty-five-turns")
    rig.world = replace(rig.world, admin_sql=throwaway.sql)
    return [
        replace(
            case,
            pace_seconds=pace,
            batches=case.batches[:batches],
            turns=case.turns[:batches],
            expect={},
        )
    ]


async def test_a_pace_that_the_limits_allow_is_never_limited(
    rig: Rig, throwaway: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Four questions 300 s apart, three turns allowed in 10 minutes: the window only
    ever holds two of them."""
    monkeypatch.setenv("WHATSAPP_CONTACT_TURNS_PER_WINDOW", "3")
    chosen = paced(rig, throwaway, 300.0, 4)
    ctx = await play(rig, chosen, [reply("בשמחה", "answered")] * 12, no_model=False)
    runs = runs_of(ctx, chosen[0].id)
    assert [r.status for r in runs] == ["pass"] * 3, [r.findings for r in runs]
    assert all(len(r.turns) == 4 for r in runs)


async def test_a_turn_that_has_to_wait_is_a_finding_limited_not_a_crash(
    rig: Rig, throwaway: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same four questions 10 s apart: the fourth is the fourth turn in ten
    minutes and waits. The case ends there, with `limited`, and what was answered so
    far is judged."""
    monkeypatch.setenv("WHATSAPP_CONTACT_TURNS_PER_WINDOW", "3")
    chosen = paced(rig, throwaway, 10.0, 4)
    ctx = await play(rig, chosen, [reply("בשמחה", "answered")] * 12, no_model=False)
    runs = runs_of(ctx, chosen[0].id)
    assert [r.status for r in runs] == ["fail"] * 3
    for run in runs:
        assert [f.name for f in run.findings] == ["limited"], run.findings
        assert len(run.turns) == 3
