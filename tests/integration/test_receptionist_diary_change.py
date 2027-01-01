"""A customer moves or cancels an appointment (T353 step 2): the real tools, the real
adapter and the real database, as the worker's job principal. Faults are put in by a
wrapper around the real adapter.

THROWAWAY ONLY: the fresh database of `test_diary.py`'s job tests, years ahead (the
job's UPDATE policy asks the database's clock). No model: no chat reaches this yet
(step 3), so `Chat` does what the turn will do: it keeps the events, hands the tools her
last reply and the customer's words, and stores what `leave` is given.

By the brief's criteria: 1 moving and cancelling; 2 whose; 3 no yes, nothing written
(the words are `apps/api/tests/test_tools_diary_change.py`'s); 4 changed in between;
5 taken in between; 6 and 7 refused; 8 unknown results and repeats; 10 after a change;
11 two appointments; 14 no customer text in the records."""

import asyncio
import json
import logging
import uuid
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Any

import pytest
from aibos_api.core.jobs.business import JobScope
from aibos_api.modules.diary.calendar_adapter import DiaryCalendar
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.receptionist import start_conversation
from aibos_api.modules.receptionist.conversations import (
    lock_conversation,
    read_events,
    write_event,
)
from aibos_api.modules.tools import (
    ATTEMPT,
    CHANGE,
    PERMISSION_BOOK,
    Change,
    ChangeAnswer,
    PresentAppointment,
    PresentAppointments,
    ToolContext,
    ToolOutcome,
    change_text,
    confirm_change,
    execute_calendar_tool,
    execute_change_proposal,
    execute_diary_proposal,
    looked_times,
    present_appointments,
    summary_text,
)
from aibos_api.modules.tools import diary_change as change_module
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_booking_tools import publish
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_diary import (  # noqa: F401
    LATER,
    Diary,
    ahead,
    door,
    later,
    when,
)
from tests.integration.test_receptionist_diary import Faulty
from tests.support.booking_world import HAIRCUT, document

pytestmark = pytest.mark.anyio

NAME, DAUGHTER = "אורית כהן", "טל כהן"


class Salon:
    """Our diary with נועה and דנה on whole hours, one hour of notice and the default
    limit of 24 hours, a published version of it, and the diary as the turn reaches
    it."""

    def __init__(self, diary: Diary, job: JobScope) -> None:
        self.diary, self.job, self.business = diary, job, diary.business
        self.calendar = Faulty(DiaryCalendar(self.scope, self.business, as_job=True))
        self.document = document()
        self.people: dict[str, str] = {}
        self.chats = 0

    def scope(self) -> AbstractAsyncContextManager[AsyncSession]:
        return self.job(self.business)

    async def open(self, **rules: Any) -> "Salon":
        diary = self.diary
        diary.target.sql(
            "insert into public.services (business_id, id, name, duration_minutes) "
            f"values ('{self.business}', '{HAIRCUT}', 'תספורת אישה', 60)"
        )
        diary.cut = HAIRCUT
        await diary.own()
        for name in ("נועה", "דנה"):
            self.people[name] = await diary.person(name)
        await self.rules(**rules)
        publish(diary.target, self.business, diary.users[0].id)
        return self

    async def rules(self, **rules: Any) -> None:
        await self.diary.ok("PUT", "/settings", {"step_minutes": 60, **rules})

    def contact(self) -> tuple[uuid.UUID, str]:
        self.chats += 1
        phone = f"+9725410000{self.chats:02}"
        (made,) = self.diary.target.sql(
            "insert into public.contacts (business_id, phone, phone_verified) values "
            f"('{self.business}', '{phone}', true) returning id"
        )
        return uuid.UUID(made), phone

    async def chat(self, contact: tuple[uuid.UUID, str] | None = None) -> "Chat":
        contact_id, phone = contact or self.contact()
        me = UserContext(user_id=self.diary.users[0].id)
        async with user_session_scope(self.diary.factory, me) as session:
            made = await start_conversation(
                session, self.business, channel="playground"
            )
        self.diary.target.sql(
            "update public.conversations set channel = 'whatsapp', "
            f"contact_id = '{contact_id}' "
            f"where id = '{made.conversation_id}'"
        )
        return Chat(self, made.conversation_id, (contact_id, phone))

    def stored(self) -> list[str]:
        """`<day> <hour> <person> <status> <customer's change>` of each."""
        return self.diary.target.sql(
            "select to_char(a.starts_at at time zone 'Asia/Jerusalem', 'DD HH24') "
            "|| ' ' || s.name || ' ' || a.status || ' ' "
            "|| coalesce(a.customer_change, '-') "
            "from public.diary_appointments a join public.diary_staff s "
            "on s.business_id = a.business_id and s.id = a.staff_id "
            f"where a.business_id = '{self.business}' order by a.starts_at, s.name"
        )

    def count(self, table: str, where: str = "true") -> int:
        return int(
            self.diary.target.sql(
                f"select count(*) from public.{table} "
                f"where business_id = '{self.business}' and {where}"
            )[0]
        )

    def written(self) -> int:
        """The changes recorded as made."""
        return self.count(
            "tool_invocations", "tool = 'change_booking' and status = 'succeeded'"
        )

    def appointment(self, hour: str, day: int = 12) -> str:
        (made,) = self.diary.target.sql(
            "select id from public.diary_appointments where business_id = "
            f"'{self.business}' and starts_at = '{ahead(hour, day)}' "
            "and status = 'booked'"
        )
        return made


@dataclass
class Chat:
    """One conversation of one contact, as the turn keeps it."""

    salon: Salon
    id: uuid.UUID
    contact: tuple[uuid.UUID, str]
    turn: int = 0
    seq: int = 0
    message: str = ""
    replies: list[tuple[int, str]] = field(default_factory=list)
    reads: list[dict[str, Any]] = field(default_factory=list)
    answered: bool = True
    unanswered: list[str] = field(default_factory=list)

    async def _write(self, session: AsyncSession, kind: str, payload: Any) -> None:
        self.seq += 1
        await write_event(
            session,
            self.salon.business,
            self.id,
            seq=self.seq,
            turn=self.turn,
            kind=kind,
            payload=payload,
            message_key=uuid.uuid4() if kind == "customer_message" else None,
        )

    async def _event(self, kind: str, payload: Any) -> None:
        async with self.salon.scope() as session:
            await self._write(session, kind, payload)

    async def says(self, message: str) -> "Chat":
        if not self.answered:
            self.unanswered.append(self.message)
        self.turn += 1
        self.message, self.answered = message, False
        await self._event("customer_message", {"text": message})
        return self

    async def reply(self, text: str) -> None:
        self.replies.append((self.turn, text))
        self.answered, self.unanswered = True, []
        await self._event("reply", {"text": text})

    async def then_create(self, hour: str) -> ToolOutcome:
        outcome = await self.create(hour)
        await self.reply("בסדר.")
        return outcome

    async def leave_apart(self, session: AsyncSession, outcome: ToolOutcome) -> None:
        """`leave` for two calls side by side, with no `enter` to number the events."""

    def context(self, **more: Any) -> ToolContext:
        values: dict[str, Any] = {
            "business_id": self.salon.business,
            "conversation_id": self.id,
            "turn": self.turn,
            "customer_texts": (self.message,),
            "permissions": frozenset({PERMISSION_BOOK}),
            "contact_phone": self.contact[1],
            "document": self.salon.document,
            "now": LATER,
            "calendar": self.salon.calendar,
            "looked": looked_times(self.reads),
            "previous_reply": self.replies[-1][1] if self.replies else None,
            "unanswered_texts": tuple(self.unanswered),
            "channel": "whatsapp",
            "reply_seen": True,  # the channel's word: she was sent the last reply
        }
        return ToolContext(**{**values, **more})

    async def enter(self, session: AsyncSession) -> None:
        await lock_conversation(session, self.id)
        rows = await read_events(session, self.salon.business, self.id)
        self.seq = rows[-1].seq if rows else 0

    async def leave(self, session: AsyncSession, outcome: ToolOutcome) -> None:
        if outcome.change is not None:
            await self._write(session, "action", {CHANGE: outcome.change})
        if outcome.action is not None:
            await self._write(session, "action", outcome.action)
        if outcome.attempt is not None:
            await self._write(session, "action", {ATTEMPT: outcome.attempt})
        for read in (outcome.read, outcome.offered):
            if read is not None:
                self.reads.append(read)
                await self._write(session, "action", {"read": read})

    async def run(self, name: str, given: dict[str, Any], **more: Any) -> ToolOutcome:
        return await execute_calendar_tool(
            self.salon.scope,
            self.context(**more),
            name,
            given,
            enter=self.enter,
            leave=self.leave,
        )

    async def look(self, day: int = 12, person: str = "נועה") -> ToolOutcome:
        return await self.run(
            "check_availability",
            {
                "service_id": str(HAIRCUT),
                "from_date": f"2037-01-{day:02}",
                "person": person,
            },
        )

    def booking(self, hour: str, person: str, name: str, day: int) -> dict[str, Any]:
        return {
            "service_id": str(HAIRCUT),
            "start": ahead(hour, day),
            "name": name,
            "phone": None,
            "person": person,
        }

    async def summary(
        self, hour: str, person: str = "נועה", *, name: str = NAME, day: int = 12
    ) -> ToolOutcome:
        """A booking's summary, shown: `propose_booking` and the reply code writes."""
        outcome = await execute_diary_proposal(
            self.salon.scope,
            self.context(),
            self.booking(hour, person, name, day),
            enter=self.enter,
        )
        if outcome.summary is not None:
            await self.reply(summary_text(outcome.summary, "he"))
        return outcome

    async def create(
        self,
        hour: str,
        person: str = "נועה",
        *,
        name: str = NAME,
        day: int = 12,
        **more: Any,
    ) -> ToolOutcome:
        given = {**self.booking(hour, person, name, day), "answers": None}
        return await self.run("create_booking", given, **more)

    async def books(
        self, hour: str, person: str = "נועה", *, name: str = NAME, day: int = 12
    ) -> ToolOutcome:
        """Look, the summary, the yes, the booking and its reply."""
        await self.says("אפשר תור?")
        assert (await self.look(day, person)).status == "succeeded"
        shown = await self.summary(hour, person, name=name, day=day)
        assert shown.summary is not None, shown.content
        await self.says("כן")
        booked = await self.create(hour, person, name=name, day=day)
        assert booked.outcome == "booked", booked.content
        await self.reply("נקבע.")
        return booked

    async def list(self, **more: Any) -> PresentAppointments:
        return await present_appointments(
            self.salon.scope, self.context(**more), enter=self.enter
        )

    async def propose(
        self,
        change: str = "cancel",
        number: int = 1,
        *,
        to: str | None = None,
        day: int = 12,
        person: str | None = None,
        listed: tuple[PresentAppointment, ...] | None = None,
        **more: Any,
    ) -> ToolOutcome:
        """One turn that calls `propose_change`; its summary is replied."""
        await self.says("אפשר לשנות?")
        if listed is None:
            listed = (await self.list(**more)).items
        outcome = await execute_change_proposal(
            self.salon.scope,
            self.context(**more),
            {
                "number": number,
                "change": change,
                "start": None if to is None else ahead(to, day),
                "person": person,
            },
            listed,
            enter=self.enter,
            leave=self.leave,
        )
        if outcome.change is not None:
            await self.reply(change_text(Change.model_validate(outcome.change), "he"))
        else:
            await self.reply("בודקת.")
        return outcome

    async def confirm(self, **more: Any) -> ChangeAnswer | None:
        answer = await confirm_change(
            self.salon.scope,
            self.context(**more),
            enter=self.enter,
            leave=self.leave,
        )
        if answer is not None:
            await self.reply(answer.text)
        return answer

    async def yes(self, message: str = "כן", **more: Any) -> ChangeAnswer | None:
        await self.says(message)
        return await self.confirm(**more)


@pytest.fixture
async def salon(later: Diary, door: JobScope) -> Salon:  # noqa: F811
    return await Salon(later, door).open()


def done(answer: ChangeAnswer | None) -> tuple[str | None, str | None]:
    assert answer is not None
    return answer.outcome.outcome, answer.outcome.error_code


def refused(outcome: ToolOutcome) -> str | None:
    return outcome.error_code


def body(outcome: ToolOutcome) -> dict[str, Any]:
    return json.loads(outcome.content)  # type: ignore[no-any-return]


async def booked(salon: Salon, hour: str = "10:00") -> Chat:
    chat = await salon.chat()
    await chat.books(hour)
    return chat


async def proposed_move(salon: Salon, to: str = "12:00", **more: Any) -> Chat:
    chat = await booked(salon)
    shown = await chat.propose("move", to=to, **more)
    assert shown.change is not None, shown.content
    return chat


# --- criterion 1: moving and cancelling -----------------------------------------------


async def test_she_moves_an_appointment_of_this_chat_and_cancels_it_in_a_later_one(
    salon: Salon,
) -> None:
    chat = await booked(salon)
    usage = salon.count("usage_events")
    row = salon.diary.target.sql(
        "select starts_at, ends_at, booking_key from public.bookings "
        f"where business_id = '{salon.business}'"
    )
    shown = await chat.propose("move", to="12:00", day=13, person="דנה")
    assert (shown.status, shown.change is not None) == ("succeeded", True)
    assert salon.stored() == ["12 10 נועה booked -"]  # nothing changed yet
    answer = await chat.yes()
    assert done(answer) == ("moved", None)
    assert answer is not None and "13.1" in answer.text and "דנה" in answer.text
    assert answer.outcome.action is not None
    assert answer.outcome.action["result"] == "moved"
    assert salon.stored() == ["13 12 דנה booked moved"]
    (kept,) = salon.diary.target.sql(
        "select extract(epoch from ends_at - starts_at)::int / 60 from "
        f"public.diary_appointments where business_id = '{salon.business}'"
    )
    assert kept == "60"

    later_chat = await salon.chat(chat.contact)
    await later_chat.says("מה התור שלי?")
    (listed,) = (await later_chat.list()).items
    assert (listed.number, listed.person, listed.name, listed.changeable) == (
        1,
        "דנה",
        NAME,
        True,
    )
    assert listed.start == when(ahead("12:00", 13))
    assert (await later_chat.propose("cancel")).change is not None
    answer = await later_chat.yes("כן, תבטלי")
    assert done(answer) == ("cancelled", None)
    assert salon.stored() == ["13 12 דנה cancelled cancelled"]
    assert (await later_chat.list()).items == ()
    assert salon.count("usage_events") == usage  # a change is no new usage
    other = await salon.chat()
    await other.books("12:00", "דנה", day=13)  # its time is free for others
    # Records: the two changes, the audit's own events and `bookings` as it was.
    assert salon.written() == 2
    assert salon.count("audit_events", "action = 'diary_appointment.moved'") == 1
    assert salon.count("audit_events", "action = 'diary_appointment.cancelled'") == 1
    assert (
        salon.diary.target.sql(
            "select starts_at, ends_at, booking_key from public.bookings "
            f"where business_id = '{salon.business}' and customer_name = '{NAME}' "
            "order by created_at limit 1"
        )
        == row
    )


async def test_there_and_back_is_two_changes_and_a_move_may_overlap_its_own_time(
    salon: Salon,
) -> None:
    await salon.rules(step_minutes=30)
    chat = await proposed_move(salon, "10:30")
    assert done(await chat.yes()) == ("moved", None)
    for to in ("10:00", "10:30", "10:00"):
        assert (await chat.propose("move", to=to)).change is not None
        assert done(await chat.yes()) == ("moved", None)
    assert salon.stored() == ["12 10 נועה booked moved"]
    assert salon.written() == 4


# --- criterion 2: whose ---------------------------------------------------------------


async def test_another_contact_and_what_is_not_hers_get_one_same_refusal(
    salon: Salon,
) -> None:
    hers = await booked(salon)
    (mine,) = (await hers.list()).items
    # The desk's own, under her number: no `bookings` row, so it is nobody's here.
    await salon.diary.book(
        salon.people["דנה"],
        ahead("14:00"),
        phone=hers.contact[1],
        customer_name=NAME,
    )
    assert [a.start.hour for a in (await hers.list()).items] == [10]

    other = await salon.chat()
    await other.says("מה התור שלי?")
    assert (await other.list()).items == ()
    refusals = [
        await other.propose(number=1),
        await other.propose("move", to="12:00"),
        # Even handed A's own entry, the row of B's conversation says whose it is.
        await other.propose(listed=(mine,)),
        await hers.propose(number=2),
    ]
    assert {refused(o) for o in refusals} == {"not_changeable"}
    assert len({o.content for o in refusals}) == 1
    assert not any(NAME in o.content or "10:00" in o.content for o in refusals)

    # A summary of A's kept in B's chat (nothing makes one): the yes finds no row.
    stolen = Change(
        action="cancel",
        event_id=mine.event_id,
        service_id=mine.service_id,
        service=mine.service,
        name=mine.name,
        start=mine.start,
        end=mine.end,
        person_id=mine.person_id,
        person=mine.person,
    )
    await other.says("תבטלי")
    await other._event("action", {CHANGE: stolen.model_dump(mode="json")})
    await other.reply(change_text(stolen, "he"))
    answer = await other.yes()
    assert done(answer) == (None, "not_changeable")
    assert answer is not None and "10:00" not in answer.text
    assert salon.stored() == ["12 10 נועה booked -", "12 14 דנה booked -"]
    assert salon.written() == 0


async def test_one_booked_before_the_migration_is_the_desks(salon: Salon) -> None:
    chat = await booked(salon)
    salon.diary.target.sql(
        "update public.diary_appointments set by_receptionist = false "
        f"where business_id = '{salon.business}'"
    )
    (listed,) = (await chat.list()).items
    assert not listed.changeable
    assert refused(await chat.propose("cancel")) == "not_changeable"
    assert refused(await chat.propose("move", to="12:00")) == "not_changeable"


# --- criterion 3: no yes, nothing changes ---------------------------------------------


async def test_what_is_no_yes_writes_nothing_and_is_the_models_to_read(
    salon: Salon,
) -> None:
    chat = await booked(salon)
    for message, more in (
        ("כן, אבל ב-12:00", {}),
        ("כן?", {}),
        ("לא", {}),
        ("כן, תבטלי", {}),  # to a move
        ("כן", {"stale_tap": True}),
        ("כן", {"unanswered_texts": ("רגע",)}),
    ):
        assert (await chat.propose("move", to="12:00")).change is not None
        assert await chat.yes(message, **more) is None, message
    # Another reply of hers came after the summary.
    await chat.reply("משהו אחר?")
    assert await chat.yes() is None
    # A second message before her answer to the first.
    assert (await chat.propose("cancel")).change is not None
    await chat.says("רגע, לא בטוח")
    assert await chat.yes() is None
    assert salon.stored() == ["12 10 נועה booked -"]
    assert salon.written() == 0
    assert "move" not in salon.calendar.calls
    assert "cancel" not in salon.calendar.calls


async def test_a_message_takes_one_summary(salon: Salon) -> None:
    chat = await booked(salon)
    listed = (await chat.list()).items
    await chat.says("לבטל, או לא, להזיז")
    given = {"number": 1, "change": "cancel", "start": None, "person": None}

    async def call() -> ToolOutcome:
        return await execute_change_proposal(
            salon.scope,
            chat.context(),
            given,
            listed,
            enter=chat.enter,
            leave=chat.leave,
        )

    assert (await call()).change is not None
    assert refused(await call()) == "already_proposed"


async def test_what_cannot_be_proposed(salon: Salon) -> None:
    chat = await booked(salon)
    for expected, more in (
        ("not_permitted", {"permissions": frozenset()}),
        ("not_available", {"simulation": True}),
        ("no_calendar", {"calendar": None}),
        ("not_permitted", {"document": document(book=False)}),
        ("outside_hours", {"document": document(outside_hours="message_only")}),
    ):
        listed = (await chat.list()).items
        outcome = await chat.propose(listed=listed, **more)
        assert refused(outcome) == expected
    assert refused(await chat.propose("move")) == "time_missing"
    assert refused(await chat.propose("move", to="10:00")) == "nothing_to_change"
    unknown = await chat.propose("move", to="12:00", person="רותם")
    assert refused(unknown) == "unknown_person"
    salon.calendar.faults["upcoming"] = [None, "before"]
    assert refused(await chat.propose("cancel")) == "calendar_unavailable"


async def test_another_person_with_no_start_keeps_the_hour(salon: Salon) -> None:
    """The paid run: "to דנה, at the same hour" came with no new start."""
    chat = await booked(salon)
    outcome = await chat.propose("move", person="דנה")
    assert outcome.change is not None
    change = Change.model_validate(outcome.change)
    assert (change.new_start, change.new_person) == (change.start, "דנה")
    # The same person and no start is still a move with no new time.
    assert refused(await chat.propose("move", person=change.person)) == "time_missing"


# --- criterion 4: changed between the summary and the yes -----------------------------


@pytest.mark.parametrize(
    ("what", "code"),
    [
        ("desk moved", "appointment_changed"),
        ("desk cancelled", "appointment_changed"),
        ("desk marked", "appointment_changed"),
        ("limit passed", "too_late"),
        ("mode changed", "no_calendar"),
    ],
)
@pytest.mark.parametrize("change", ["move", "cancel"])
async def test_what_changed_in_between_stops_it_and_is_said(
    salon: Salon, change: str, what: str, code: str
) -> None:
    chat = await booked(salon)
    to = "12:00" if change == "move" else None
    assert (await chat.propose(change, to=to)).change is not None
    made = salon.appointment("10:00")
    more: dict[str, Any] = {}
    if what == "desk moved":
        await salon.diary.ok(
            "POST", f"/appointments/{made}/move", {"starts_at": ahead("15:00")}
        )
    elif what == "desk cancelled":
        await salon.diary.ok("POST", f"/appointments/{made}/cancel")
    elif what == "desk marked":
        salon.diary.target.sql(
            "update public.diary_appointments set status = 'no_show' "
            f"where id = '{made}'"
        )
    elif what == "limit passed":
        more["now"] = when(ahead("08:00"))
    else:
        salon.diary.target.sql(
            "update public.diary_settings set mode = 'google' "
            f"where business_id = '{salon.business}'"
        )
    before = salon.stored()
    answer = await chat.yes(**more)
    assert done(answer) == (None, code)
    assert salon.stored() == before
    assert salon.written() == 0
    assert answer is not None
    now_said = answer.text.splitlines()[-1]
    if what == "desk moved":
        assert "15:00" in now_said
    elif what in ("desk cancelled", "desk marked"):
        assert "אינו מופיע" in now_said
    else:
        assert "10:00" in now_said


async def test_a_yes_in_a_chat_whose_calendar_is_no_longer_the_diary(
    salon: Salon,
) -> None:
    chat = await proposed_move(salon)
    answer = await chat.yes(calendar=None)
    assert done(answer) == (None, "no_calendar")
    assert salon.stored() == ["12 10 נועה booked -"]


# --- criterion 5: the new time is taken -----------------------------------------------


async def test_a_time_taken_before_the_yes_keeps_the_old_one_and_offers_others(
    salon: Salon,
) -> None:
    chat = await proposed_move(salon)
    await salon.diary.book(salon.people["נועה"], ahead("12:00"))
    answer = await chat.yes()
    assert done(answer) == (None, "slot_taken")
    assert answer is not None
    assert "13:00" in answer.text and "10:00" in answer.text.splitlines()[-1]
    assert answer.outcome.offered is not None
    assert 0 < len(answer.outcome.offered["slots"]) <= 4
    assert salon.stored() == ["12 10 נועה booked -", "12 12 נועה booked -"]
    # At the summary it is the same, with the times for the model.
    shown = await chat.propose("move", to="12:00")
    assert (refused(shown), shown.change) == ("slot_taken", None)
    assert body(shown)["slots"][0]["start"][11:16] == "12:00"
    assert shown.offered is not None


async def test_two_contacts_to_one_time_twenty_rounds(salon: Salon) -> None:
    days = range(12, 22)
    first, second = salon.contact(), salon.contact()
    for round_ in range(20):
        day, person = days[round_ % 10], ("נועה", "דנה")[round_ // 10]
        chats = []
        for contact, hour in ((first, "09:00"), (second, "11:00")):
            chat = await salon.chat(contact)
            await chat.books(hour, person, day=day)
            number = next(
                a.number
                for a in (await chat.list()).items
                if a.start == when(ahead(hour, day))
            )
            shown = await chat.propose("move", number, to="15:00", day=day)
            assert shown.change is not None, shown.content
            chats.append(chat)
        both = await asyncio.gather(*(c.yes() for c in chats))
        assert sorted(a.outcome.error_code or "moved" for a in both if a) == [
            "moved",
            "slot_taken",
        ]
        # Cancel both, so that the next round's list starts empty.
        salon.diary.target.sql(
            "update public.diary_appointments set status = 'cancelled' "
            f"where business_id = '{salon.business}' and status = 'booked'"
        )


# --- criteria 6 and 7: refused, the old time kept -------------------------------------


@pytest.mark.parametrize(
    ("what", "code"),
    [
        ("off the step", "slot_taken"),
        ("time off", "slot_taken"),
        ("inactive person", "unknown_person"),
        ("no other person", "no_other_person"),
        ("not published", "service_not_bookable"),
        ("approval", "approval_needed"),
        ("inside the limit", "too_late"),
    ],
)
async def test_a_move_the_rules_refuse(salon: Salon, what: str, code: str) -> None:
    chat = await booked(salon)
    to, person = "12:00", None
    more: dict[str, Any] = {}
    if what == "off the step":
        to = "12:15"
    elif what == "time off":
        await salon.diary.ok(
            "POST",
            "/time-off",
            {
                "starts_at": ahead("12:00"),
                "ends_at": ahead("14:00"),
                "staff_id": salon.people["נועה"],
            },
        )
    elif what == "inactive person":
        person = "דנה"
        salon.diary.target.sql(
            "update public.diary_staff set is_active = false "
            f"where id = '{salon.people['דנה']}'"
        )
    elif what == "no other person":
        person = "דנה"
        await salon.rules(customer_picks_staff=False)
    elif what == "not published":
        more["document"] = document().model_copy(update={"services": []})
    elif what == "approval":
        await salon.rules(approval="always")
    else:
        more["now"] = when(ahead("08:00"))
    listed = (await chat.list()).items
    outcome = await chat.propose("move", to=to, person=person, listed=listed, **more)
    assert (refused(outcome), outcome.change) == (code, None)
    assert salon.stored() == ["12 10 נועה booked -"]


@pytest.mark.parametrize(
    "what",
    ["notice", "horizon", "break", "closed date", "gap", "does not do it"],
)
async def test_a_move_outside_the_diary_s_rules_is_refused_too(
    salon: Salon, what: str
) -> None:
    diary, noa = salon.diary, salon.people["נועה"]
    chat = await booked(salon)
    to, person, day = "12:00", None, 12
    more: dict[str, Any] = {}
    if what == "notice":  # one hour of it, and no limit that would stop it first
        await salon.rules(cancel_until_minutes=0)
        to, more["now"] = "09:00", when(ahead("08:30"))
    elif what == "horizon":
        await salon.rules(horizon_days=10)
        day = 25
    elif what == "break":
        hours = [
            {"weekday": weekday, "starts_at": start, "ends_at": end}
            for weekday in range(7)
            for start, end in (("09:00", "13:00"), ("14:00", "17:00"))
        ]
        given = {"name": "נועה", "service_ids": [str(HAIRCUT)], "hours": hours}
        await diary.ok("PUT", f"/staff/{noa}", given)
        to = "13:00"
    elif what == "closed date":
        diary.target.sql(
            "insert into public.business_hours (business_id, on_date, is_closed) "
            f"values ('{salon.business}', '2037-01-13', true)"
        )
        day = 13
    elif what == "gap":
        await salon.rules(gap_minutes=30)
        await diary.book(noa, ahead("12:00"))
        to = "13:00"
    else:
        person = "מיכל"
        await diary.person(person, service_ids=[])
    before = salon.stored()
    outcome = await chat.propose("move", to=to, day=day, person=person, **more)
    code = "unknown_person" if what == "does not do it" else "slot_taken"
    assert (refused(outcome), outcome.change) == (code, None), outcome.content
    assert salon.stored() == before and salon.written() == 0


async def test_on_a_first_visit_salon_only_one_who_came_before_moves(
    salon: Salon,
) -> None:
    chat = await booked(salon)
    await salon.rules(approval="first_visit")
    assert refused(await chat.propose("move", to="12:00")) == "approval_needed"
    salon.diary.target.sql(
        "insert into public.diary_appointments (business_id, staff_id, service_id, "
        "service_name, starts_at, ends_at, customer_name, phone, request_key) values "
        f"('{salon.business}', '{salon.people['נועה']}', '{HAIRCUT}', 'תספורת אישה', "
        f"'2020-01-05T10:00:00Z', '2020-01-05T11:00:00Z', '{NAME}', "
        f"'{chat.contact[1]}', gen_random_uuid())"
    )
    assert (await chat.propose("move", to="12:00")).change is not None
    assert done(await chat.yes()) == ("moved", None)


async def test_another_business_s_appointment_is_the_same_refusal(
    salon: Salon,
) -> None:
    diary = salon.diary
    theirs = await Salon(
        Diary(diary.target, diary.client, diary.users[::-1], diary.factory),
        salon.job,
    ).open()
    there = await booked(theirs)
    (listed,) = (await there.list()).items

    # The same phone, writing to this salon: nothing of the other one's.
    here = await salon.chat()
    await here.says("מה התור שלי?")
    assert (await here.list()).items == ()
    outcome = await here.propose(listed=(listed,))
    assert refused(outcome) == "not_changeable" and "10:00" not in outcome.content
    assert theirs.stored() == ["12 10 נועה booked -"]
    assert theirs.written() == 0


async def test_cancelling_in_a_salon_that_approves_and_a_limit_of_nothing(
    salon: Salon,
) -> None:
    chat = await booked(salon)
    await salon.rules(approval="always")
    assert (await chat.propose("cancel")).change is not None
    assert done(await chat.yes()) == ("cancelled", None)

    await salon.rules(approval="never", cancel_until_minutes=0)
    other = await booked(salon, "11:00")
    minute_before = when(ahead("10:59"))
    assert (await other.propose("cancel", now=minute_before)).change is not None
    assert done(await other.yes(now=minute_before)) == ("cancelled", None)


# --- criterion 8: unknown results and repeats -----------------------------------------


async def proposed(salon: Salon, change: str) -> Chat:
    chat = await booked(salon)
    to = "12:00" if change == "move" else None
    assert (await chat.propose(change, to=to)).change is not None
    salon.calendar.calls.clear()
    return chat


def after(change: str) -> list[str]:
    moved = "12 12 נועה booked moved"
    return [moved if change == "move" else "12 10 נועה cancelled cancelled"]


@pytest.mark.parametrize("change", ["move", "cancel"])
@pytest.mark.parametrize("fault", ["after", "hang"])
async def test_a_lost_answer_is_read_back_and_said_done(
    salon: Salon, monkeypatch: pytest.MonkeyPatch, change: str, fault: str
) -> None:
    monkeypatch.setattr(change_module, "CALENDAR_CALL_SECONDS", 2.0)
    chat = await proposed(salon, change)
    salon.calendar.faults[change] = [fault]
    answer = await chat.yes()
    assert done(answer)[1] is None
    assert salon.calendar.calls.count(change) == 1
    assert (salon.stored(), salon.written()) == (after(change), 1)


@pytest.mark.parametrize("change", ["move", "cancel"])
async def test_a_write_that_never_arrived_is_not_known_and_not_written_again(
    salon: Salon, change: str
) -> None:
    chat = await proposed(salon, change)
    salon.calendar.faults[change] = ["before"]
    answer = await chat.yes()
    assert done(answer) == (None, "change_unconfirmed")
    assert answer is not None and "לא ידוע" in answer.text
    assert await chat.yes() is None  # her last reply asks for no change
    assert salon.calendar.calls.count(change) == 1
    assert (salon.stored(), salon.written()) == (["12 10 נועה booked -"], 0)


@pytest.mark.parametrize("change", ["move", "cancel"])
async def test_a_lost_answer_with_a_failed_read_back_is_not_known(
    salon: Salon, change: str
) -> None:
    chat = await proposed(salon, change)
    salon.calendar.faults[change] = ["after"]
    salon.calendar.faults["read_booking"] = ["before"]
    assert done(await chat.yes()) == (None, "change_unconfirmed")
    assert (salon.stored(), salon.written()) == (after(change), 0)
    # The chat hears the present truth from the list.
    listed = (await chat.list()).items
    assert [a.start.hour for a in listed] == ([12] if change == "move" else [])


@pytest.mark.parametrize("change", ["move", "cancel"])
async def test_a_stop_before_the_records_heals_on_the_next_yes(
    salon: Salon, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    chat = await proposed(salon, change)

    async def dies(*_: Any) -> ToolOutcome:
        raise RuntimeError("the process stopped")

    await chat.says("כן")
    with monkeypatch.context() as broken:
        broken.setattr(change_module, "_record", dies)
        with pytest.raises(RuntimeError):
            await chat.confirm()
    assert (salon.stored(), salon.written()) == (after(change), 0)
    answer = await chat.yes()  # the turn before it got no reply
    assert done(answer)[1] is None
    assert (salon.stored(), salon.written()) == (after(change), 1)
    assert salon.count("audit_events", "action like 'diary_appointment.%ed'") == (
        salon.count("audit_events", "action = 'diary_appointment.added'") + 1
    )


@pytest.mark.parametrize("change", ["move", "cancel"])
async def test_a_change_whose_reply_cannot_be_kept_still_keeps_its_row(
    salon: Salon, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """Review Q6: the diary has the change and the turn was closed meanwhile, so the
    chat's transaction fails; the row is kept alone."""
    chat = await proposed(salon, change)
    keep = chat.leave

    async def closed(session: AsyncSession, outcome: ToolOutcome) -> None:
        if outcome.action is not None:
            raise RuntimeError("the turn was closed")
        await keep(session, outcome)

    await chat.says("כן")
    with monkeypatch.context() as broken:
        broken.setattr(chat, "leave", closed)
        with pytest.raises(RuntimeError):
            await chat.confirm()
    assert (salon.stored(), salon.written()) == (after(change), 1)


@pytest.mark.parametrize("change", ["move", "cancel"])
async def test_a_redelivered_yes_never_writes_again_after_the_desk_undid_it(
    salon: Salon, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """Review S5: the process stops after the diary committed and before any record;
    the desk puts the appointment back; the same "כן" is handled again."""
    chat = await proposed(salon, change)

    async def dies(*_: Any) -> ToolOutcome:
        raise RuntimeError("the process stopped")

    await chat.says("כן")
    with monkeypatch.context() as broken:
        broken.setattr(change_module, "_record", dies)
        with pytest.raises(RuntimeError):
            await chat.confirm()
    assert (salon.stored(), salon.written()) == (after(change), 0)
    salon.diary.target.sql(
        "update public.diary_appointments set status = 'booked', customer_change = "
        f"null, starts_at = '{ahead('10:00')}', ends_at = '{ahead('11:00')}' "
        f"where business_id = '{salon.business}'"
    )
    answer = await chat.yes()
    assert done(answer) == (None, "change_not_made")
    assert answer is not None and "10:00" in answer.text.splitlines()[-1]
    assert salon.calendar.calls.count(change) == 1  # read, never written again
    assert (salon.stored(), salon.written()) == (["12 10 נועה booked -"], 0)
    assert await chat.yes() is None


@pytest.mark.parametrize("change", ["move", "cancel"])
async def test_a_stop_between_the_marker_and_the_write_is_said_and_proposed_again(
    salon: Salon, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    chat = await proposed(salon, change)

    async def dies(*_: Any) -> Any:
        raise RuntimeError("the process stopped")

    await chat.says("כן")
    with monkeypatch.context() as broken:
        broken.setattr(change_module, "_write", dies)
        with pytest.raises(RuntimeError):
            await chat.confirm()
    answer = await chat.yes()
    assert done(answer) == (None, "change_not_made")
    assert salon.calendar.calls.count(change) == 0
    assert (salon.stored(), salon.written()) == (["12 10 נועה booked -"], 0)
    # A new summary is a new attempt.
    to = "12:00" if change == "move" else None
    assert (await chat.propose(change, to=to)).change is not None
    assert done(await chat.yes())[1] is None
    assert (salon.stored(), salon.written()) == (after(change), 1)


@pytest.mark.parametrize("change", ["move", "cancel"])
async def test_one_yes_twice_is_one_change(salon: Salon, change: str) -> None:
    chat = await proposed(salon, change)
    await chat.says("כן")
    context = chat.context()

    async def confirm() -> ChangeAnswer | None:
        return await confirm_change(salon.scope, context, leave=chat.leave_apart)

    both = await asyncio.gather(confirm(), confirm())
    assert [done(a)[1] for a in both] == [None, None]
    assert sorted(a.outcome.repeat for a in both if a) == [False, True]
    assert (salon.stored(), salon.written()) == (after(change), 1)
    assert both[0] is not None
    await chat.reply(both[0].text)
    assert await chat.yes() is None  # an old "כן" again


async def test_the_same_yes_again_after_the_desk_undid_it_says_so(
    salon: Salon,
) -> None:
    chat = await proposed_move(salon)
    await chat.says("כן")
    assert done(await confirm_change(salon.scope, chat.context())) == ("moved", None)
    made = salon.appointment("12:00")
    await salon.diary.ok(
        "POST", f"/appointments/{made}/move", {"starts_at": ahead("15:00")}
    )
    # The same message handled again (its reply was never written).
    answer = await chat.confirm()
    assert done(answer) == (None, "appointment_changed")
    assert salon.stored() == ["12 15 נועה booked -"]


async def test_two_chats_of_one_contact_change_it_at_most_once(
    salon: Salon,
) -> None:
    contact = salon.contact()
    first, second = await salon.chat(contact), await salon.chat(contact)
    await first.books("10:00")
    assert (await first.propose("move", to="12:00")).change is not None
    assert (await second.propose("cancel")).change is not None
    both = await asyncio.gather(first.yes(), second.yes())
    assert sorted(a.outcome.error_code or "done" for a in both if a) == [
        "appointment_changed",
        "done",
    ]
    assert salon.written() == 1


@pytest.mark.parametrize("change", ["move", "cancel"])
async def test_the_desk_and_her_yes_together(salon: Salon, change: str) -> None:
    chat = await proposed(salon, change)
    made = salon.appointment("10:00")
    answer, desk = await asyncio.gather(
        chat.yes(),
        salon.diary.call(
            "POST", f"/appointments/{made}/move", {"starts_at": ahead("15:00")}
        ),
    )
    assert answer is not None
    if answer.outcome.error_code is None:  # hers came first
        assert salon.written() == 1
    else:
        assert answer.outcome.error_code == "appointment_changed"
        assert desk.status_code == 200
        assert (salon.stored(), salon.written()) == (["12 15 נועה booked -"], 0)


# --- criterion 10: after a change -----------------------------------------------------


@pytest.mark.parametrize("by", ["desk cancels", "desk moves", "she cancels"])
async def test_the_same_time_is_booked_again_after_a_new_summary_and_yes(
    salon: Salon, by: str
) -> None:
    chat = await booked(salon)
    made = salon.appointment("10:00")
    if by == "desk cancels":
        await salon.diary.ok("POST", f"/appointments/{made}/cancel")
        assert (await chat.list()).items == ()
    elif by == "desk moves":
        await salon.diary.ok(
            "POST", f"/appointments/{made}/move", {"starts_at": ahead("15:00")}
        )
        assert [a.start.hour for a in (await chat.list()).items] == [15]
    else:
        assert (await chat.propose("cancel")).change is not None
        assert done(await chat.yes()) == ("cancelled", None)

    # An old "כן", with no summary after the booking: nothing.
    await chat.says("כן")
    old = await chat.then_create("10:00")
    assert (old.error_code, old.outcome) == ("booking_changed", None)
    assert salon.count("bookings") == 1

    await chat.says("בעצם כן רוצה ב-10:00")
    shown = await chat.summary("10:00")
    assert shown.summary is not None, shown.content
    await chat.says("כן")
    again = await chat.create("10:00")
    assert (again.outcome, again.repeat) == ("booked", False), again.content
    await chat.reply("נקבע.")
    assert salon.count("bookings") == 2
    hours = [a.start.hour for a in (await chat.list()).items]
    assert hours == ([10, 15] if by == "desk moves" else [10])
    # That yes twice: the same booking, once.
    await chat.says("כן")
    twice = await chat.then_create("10:00")
    assert (twice.outcome, twice.repeat) == ("booked", True), twice.content
    assert salon.count("bookings") == 2
    # And a third, after that one was cancelled too.
    last = salon.appointment("10:00")
    await salon.diary.ok("POST", f"/appointments/{last}/cancel")
    await chat.says("כן")
    gone = await chat.then_create("10:00")
    assert gone.error_code == "booking_changed"
    await chat.says("שוב ב-10:00")
    assert (await chat.summary("10:00")).summary is not None
    await chat.says("כן")
    assert (await chat.create("10:00")).outcome == "booked"
    assert salon.count("bookings") == 3


async def test_an_appointment_moved_later_is_listed_once_its_first_time_passed(
    salon: Salon,
) -> None:
    chat = await proposed_move(salon, "12:00", day=15)
    assert done(await chat.yes()) == ("moved", None)
    later_chat = await salon.chat(chat.contact)
    (listed,) = (await later_chat.list(now=when(ahead("08:00", 14)))).items
    assert listed.start == when(ahead("12:00", 15))


# --- criterion 11: two appointments ---------------------------------------------------


async def test_two_appointments_are_numbered_and_the_summary_names_the_one(
    salon: Salon,
) -> None:
    chat = await salon.chat()
    await chat.books("14:00")
    await chat.books("10:00", "דנה", name=DAUGHTER)
    listed = (await chat.list()).items
    assert [(a.number, a.name, a.start.hour) for a in listed] == [
        (1, DAUGHTER, 10),
        (2, NAME, 14),
    ]
    shown = await chat.propose("cancel", number=1)
    assert shown.change is not None and shown.change["name"] == DAUGHTER
    assert DAUGHTER in chat.replies[-1][1]
    assert done(await chat.yes()) == ("cancelled", None)
    assert salon.stored() == [
        "12 10 דנה cancelled cancelled",
        "12 14 נועה booked -",
    ]


# --- criterion 14: no customer text in the records ------------------------------------


async def test_no_name_or_phone_in_the_records_a_database_error_included(
    salon: Salon, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="aibos_api")
    chat = await proposed(salon, "cancel")
    target = salon.diary.target
    target.sql(
        "alter table public.diary_appointments add constraint t353_forced "
        "check (status <> 'cancelled') not valid"
    )
    try:
        answer = await chat.yes()
    finally:
        target.sql("alter table public.diary_appointments drop constraint t353_forced")
    assert done(answer)[0] is None
    assert (salon.stored(), salon.written()) == (["12 10 נועה booked -"], 0)
    assert (await chat.propose("cancel")).change is not None
    assert done(await chat.yes()) == ("cancelled", None)
    records = [
        *target.sql(
            "select row_to_json(t)::text from public.tool_invocations t "
            f"where business_id = '{salon.business}'"
        ),
        *target.sql(
            "select row_to_json(a)::text from public.audit_events a "
            f"where business_id = '{salon.business}'"
        ),
        *(
            f"{r.getMessage()} {r.__dict__.get('fields')} {r.exc_text}"
            for r in caplog.records
        ),
    ]
    assert records
    for secret in (NAME, chat.contact[1], chat.contact[1][-7:]):
        assert not any(secret in line for line in records)
