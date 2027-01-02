"""`make demo-gift` (T373): the gift of a regular customer on the demo salon, to try.
LOCAL ONLY.

    make demo-salon   (once, before)
    make demo-gift

It adds one person, switches the demo salon to our own diary, writes seven months of
visits of 40 invented customers with her (most who reached the number already had their
gift), turns the gift on as if it had been on since the first of them, and books two for
today: one whose gift is due and one in the middle. A number and words the owner saved
on the gift page are kept.

THE SAME WAY IN AS THE APP, as `demo_salon.py`: the demo user's own session and the
diary's own services, with a clock in the past for the history, which no screen can do.
No SQL of its own, no model call, no message to anyone. It refuses, before anything is
read or sent, unless the stack is this computer's (`demo_salon.refusal`).

CAN BE REPEATED. Run again on the same day it writes nothing. On a later day it adds
that day's two appointments only: the history stays as it is, with whatever the owner
changed in it.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.core.errors import AppError
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.diary.appointments import (
    add_appointment,
    find_appointment,
    list_appointments,
)
from aibos_api.modules.diary.gift_desk import (
    day_marks,
    press_gift,
    read_rule,
    read_terms,
    save_rule,
)
from aibos_api.modules.diary.models import (
    AppointmentRequest,
    GiftRuleRequest,
    Mode,
    Shift,
    StaffRequest,
)
from aibos_api.modules.diary.staff import read_staff, save_staff
from aibos_api.modules.diary.store import read_mode, read_services
from aibos_api.modules.diary.switch import (
    SwitchRefused,
    switch_list,
    switch_to_own,
)
from aibos_api.modules.diary.switch_models import SwitchList, SwitchPress
from aibos_api.modules.identity.businesses import BusinessView, business_zone
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.connections import google_account
from aibos_api.modules.tools.switch_reads import SwitchBookings
from pydantic import ValidationError

demo_salon: Any = importlib.import_module("demo_salon")

PERSON = "רוני (הדגמה)"
GIFT = "חפיפה וקרם עיצוב"
# What is ahead in another calendar is the owner's to decide on, appointment by
# appointment: a script does not.
SWITCH_FIRST = (
    "The demo salon has a Google Calendar connected, or appointments ahead in another "
    "calendar. Switch it to our diary on 'חיבורים' first, then run this again. Nothing "
    "was switched."
)
VISITS = 5  # when the owner saved no number
DAYS = 210  # seven months of history
CUSTOMERS = 40
# The days between the visits of the invented regulars; their median is five weeks.
GAPS = (28, 35, 35, 42, 35, 49, 21, 63)
NAMES = (
    "אביגיל",
    "אדוה",
    "אורלי",
    "איילת",
    "אלה",
    "אפרת",
    "בר",
    "גלית",
    "דנית",
    "הדס",
    "ורד",
    "זוהר",
    "חגית",
    "טל",
    "יעל",
    "כרמית",
    "ליאור",
    "מאיה",
    "מור",
    "נטע",
)
HISTORY_MINUTES = 15  # one quarter of an hour of her day for each customer
DUE_AT, MIDDLE_AT = time(10, 0), time(11, 0)


def customer(index: int) -> tuple[str, str]:
    """An invented name and phone."""
    name = f"{NAMES[index % len(NAMES)]} {'כ' if index < len(NAMES) else 'ל'}׳"
    return name, f"+97250000{1000 + index}"


def history_days(index: int, visits: int) -> list[int]:
    """How many days before the first run each of a customer's visits was, the newest
    first. The first customer is one visit short of the gift, the second in the
    middle."""
    if index == 0:
        gap = min(35, (DAYS - 10) // (visits - 1))
        return [5 + gap * k for k in range(visits - 1)]
    if index == 1:
        return [9 + 35 * k for k in range(min(2, visits - 2))]
    gap = GAPS[index % len(GAPS)]
    return list(range(1 + (index * 5) % gap, DAYS, gap))


def key(business_id: uuid.UUID, what: str) -> uuid.UUID:
    """The request key of one demo appointment: the same again, so written once."""
    return uuid.uuid5(business_id, f"demo-gift/{what}")


class Demo:
    """One run on one business."""

    def __init__(
        self,
        settings: Settings,
        factory: SessionFactory,
        user: UserContext,
        business: BusinessView,
        now: datetime,
    ) -> None:
        # The history is older than the desk may add by hand.
        self.settings = settings.model_copy(update={"diary_days_back": 366})
        self.factory, self.user, self.now = factory, user, now
        self.business_id = business.id
        self.zone: ZoneInfo = business_zone(business.time_zone)
        self.today = now.astimezone(self.zone).date()

    def scope(self) -> Any:
        return user_session_scope(self.factory, self.user)

    def at(self, day: date, hour: time = time.min) -> datetime:
        return datetime.combine(day, hour, self.zone)

    async def found(self, what: str) -> Any:
        async with self.scope() as session:
            return await find_appointment(
                session,
                self.business_id,
                "request_key",
                key(self.business_id, what),
            )

    def request(
        self,
        what: str,
        who: int,
        start: datetime,
        staff_id: uuid.UUID,
        service_id: uuid.UUID,
        minutes: int,
    ) -> AppointmentRequest:
        name, phone = customer(who)
        return AppointmentRequest(
            request_key=key(self.business_id, what),
            staff_id=staff_id,
            service_id=service_id,
            starts_at=start,
            duration_minutes=minutes,
            customer_name=name,
            phone=phone,
            outside_rules=True,
        )

    async def person(self) -> tuple[uuid.UUID, uuid.UUID]:
        """The demo's own person and the treatment she is booked for."""
        async with self.scope() as session:
            services = await read_services(session, self.business_id)
            if not services:
                raise demo_salon.DemoError(demo_salon.NO_SALON)
            service = min(services, key=lambda one: services[one].name)
            for person in await read_staff(session, self.business_id, self.now):
                if person.name == PERSON:
                    return person.id, service
            hours = [
                Shift(weekday=day, starts_at="09:00", ends_at="18:00")
                for day in range(7)
            ]
            made = await save_staff(
                session,
                self.business_id,
                None,
                StaffRequest(name=PERSON, service_ids=[service], hours=hours),
                self.now,
                limit=self.settings.diary_staff_limit,
            )
            return made.id, service

    async def own_diary(self) -> None:
        """The switch itself (T354), with nothing to decide on, or a word and no
        switch."""
        async with self.scope() as session:
            if await read_mode(session, self.business_id) is Mode.OWN:
                return
            connected = await google_account(session, self.business_id) is not None
        ports: dict[str, Any] = {
            "google": None,
            "bookings": SwitchBookings(),
            "settings": self.settings,
        }
        try:
            seen = await switch_list(self.scope, self.business_id, self.now, **ports)
            if connected or seen.not_read:
                raise demo_salon.DemoError(SWITCH_FIRST)
            press = SwitchPress(seen_at=seen.seen_at, fingerprint=seen.fingerprint)
            done = await switch_to_own(
                self.scope, self.business_id, press, self.now, **ports
            )
        except SwitchRefused as error:
            raise demo_salon.DemoError(
                f"The switch to our diary was refused ({error.reason.value})."
            ) from None
        if isinstance(done, SwitchList):
            raise demo_salon.DemoError(SWITCH_FIRST)

    async def turn_on(self, first: date) -> tuple[int, date]:
        """The gift on since `first` or before: the number of visits and the first day
        that counts. The owner's own number and words stay."""
        async with self.scope() as session:
            rule = await read_rule(session, self.business_id, self.now)
            visits, gift = rule.visits or VISITS, rule.gift or GIFT
            if rule.on and rule.since is not None and rule.since <= first:
                return visits, rule.since
            if rule.on:
                off = GiftRuleRequest(visits=visits, gift=gift, on=False)
                await save_rule(session, self.business_id, off, self.now)
            on = GiftRuleRequest(visits=visits, gift=gift, on=True)
            await save_rule(session, self.business_id, on, self.at(first, time(12)))
            return visits, first

    async def history(
        self, anchor: date, visits: int, staff_id: uuid.UUID, service_id: uuid.UUID
    ) -> None:
        """What is not there yet, oldest first. A regular's every `visits`th visit gets
        "given" in the transaction that adds it, so a later run never gives again."""
        for who in range(CUSTOMERS):
            days = history_days(who, visits)
            start_of_day = timedelta(hours=8, minutes=HISTORY_MINUTES * who)
            for number, back in enumerate(reversed(days), 1):
                what = f"history/{who}/{len(days) - number}"
                if await self.found(what) is not None:
                    continue
                start = self.at(anchor - timedelta(days=back)) + start_of_day
                asked = self.request(
                    what, who, start, staff_id, service_id, HISTORY_MINUTES
                )
                async with self.scope() as session:
                    made, _ = await add_appointment(
                        session,
                        self.business_id,
                        asked,
                        self.now,
                        settings=self.settings,
                    )
                    if who > 1 and number % visits == 0:
                        await press_gift(
                            session,
                            self.business_id,
                            made.id,
                            True,
                            made.ends_at + timedelta(hours=1),
                        )

    async def choose(self, since: date, visits: int) -> tuple[int | None, int | None]:
        """Whose next visit would be due, and whose would be in the middle."""
        async with self.scope() as session:
            listed = await list_appointments(
                session, self.business_id, self.at(since), self.at(self.today)
            )
            gift = await day_marks(session, self.business_id, listed, self.now)
        assert gift is not None  # `own_diary` and `turn_on` ran before
        latest = {
            one.phone: gift.marks[one.id] for one in listed if one.id in gift.marks
        }
        following = {
            phone: 1 if mark.given else min(mark.visit + 1, visits)
            for phone, mark in latest.items()
        }
        numbers = [following.get(customer(who)[1], 0) for who in range(CUSTOMERS)]
        due = next((w for w, n in enumerate(numbers) if n == visits), None)
        middle = next((w for w, n in enumerate(numbers) if 1 < n < visits), None)
        return due, middle

    async def write(self) -> bool:
        """False: today's appointments are there already, and nothing was written."""
        due_key, middle_key = f"today/{self.today}/due", f"today/{self.today}/middle"
        if await self.found(due_key) or await self.found(middle_key):
            return False
        staff_id, service_id = await self.person()
        await self.own_diary()
        newest = await self.found("history/0/0")
        anchor = (
            self.today
            if newest is None
            else newest.starts_at.astimezone(self.zone).date()
            + timedelta(days=history_days(0, VISITS)[0])
        )
        visits, since = await self.turn_on(anchor - timedelta(days=DAYS))
        await self.history(anchor, visits, staff_id, service_id)
        due, middle = await self.choose(since, visits)
        async with self.scope() as session:  # both or neither
            for what, who, hour in (
                (due_key, due, DUE_AT),
                (middle_key, middle, MIDDLE_AT),
            ):
                if who is None:
                    continue
                start = self.at(self.today, hour)
                asked = self.request(what, who, start, staff_id, service_id, 30)
                await add_appointment(
                    session,
                    self.business_id,
                    asked,
                    self.now,
                    settings=self.settings,
                )
        return True

    async def show(self, term: Any) -> None:
        async with self.scope() as session:
            listed = await list_appointments(
                session,
                self.business_id,
                self.at(self.today),
                self.at(self.today + timedelta(days=1)),
            )
            gift = await day_marks(session, self.business_id, listed, self.now)
            if gift is None:
                term.say(
                    "The gift is off, or the salon is on Google Calendar: nothing is "
                    "marked. Turn it on again on its page."
                )
                return
            terms = await read_terms(session, self.business_id, self.now)
        term.say(f"TODAY IN THE DIARY ({self.today})")
        term.say("-" * 56)
        for one in listed:
            mark = gift.marks.get(one.id)
            if mark is None:
                continue
            said = f"visit {mark.visit} of {gift.visits}"
            if mark.due:
                said += ", a gift is due"
            elif mark.given:
                said += ", the gift was given"
            hour = one.starts_at.astimezone(self.zone).strftime("%H:%M")
            term.paragraph(f"{hour}  {said}", one.customer_name)
        term.paragraph("The gift:", gift.gift)
        replay = next(r for r in terms.replay if r.visits == terms.suggested)
        term.say()
        term.say(
            f"The gift page suggests {terms.suggested} visits from the salon's own "
            f"diary: {replay.gifts} gifts on {terms.recent_visits} visits in the "
            "last 91 days."
        )


async def run(
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    term: Any,
    now: datetime,
) -> None:
    salon = demo_salon.load_demo()
    engine = create_engine(settings)
    try:
        factory = create_session_factory(engine)
        await demo_salon.check_database(factory)
        user = await demo_salon.demo_user(settings, transport, may_sign_up=False)
        business = await demo_salon.find_salon(factory, user, salon.business.name)
        if business is None:
            raise demo_salon.DemoError(demo_salon.NO_SALON)
        demo = Demo(settings, factory, user, business, now)
        term.say("Preparing the demo (the first run takes a few seconds) ...")
        written = await demo.write()
        term.say()
        if written:
            term.say(
                "Done. The demo salon now uses our own diary, so the receptionist "
                "books in it."
            )
        else:
            term.say("Nothing was written: today's appointments are already there.")
        term.say()
        await demo.show(term)
    finally:
        await engine.dispose()
    term.say()
    demo_salon.show_signin(term)
    home = f"{demo_salon.WEB_ADDRESS}/businesses/{business.id}"
    term.say()
    term.say("TRY IT")
    term.say("-" * 56)
    term.say("  1. Start the app:   make start      (Ctrl-C stops it)")
    term.say(f"  2. The overview:    {home}")
    term.say(f"  3. The diary:       {home}/diary")
    term.say(f"  4. The gift:        {home}/diary/gift")
    term.say("  Guide: docs/runbooks/regular-customer-gift.md")
    term.say()
    term.say("TO GO BACK to Google Calendar, on 'חיבורים':")
    term.say(f"  {home}/integrations")


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    now: datetime | None = None,
) -> int:
    """0 on success, 1 when something must be done first, 2 when the stack is not
    local."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    argparse.ArgumentParser(prog="demo_gift").parse_args(argv)
    term = demo_salon.Terminal()
    try:
        settings = settings or load_settings()
    except ValidationError:
        term.say(demo_salon.STACK_DOWN)
        return 1
    why = demo_salon.refusal(settings)
    if why is not None:
        term.say("Stopped: this only runs on your own computer's local stack.")
        term.say(f"  {why}")
        term.say("Nothing was done.")
        return 2
    try:
        asyncio.run(run(settings, transport, term, now or datetime.now(UTC)))
    except demo_salon.DemoError as problem:
        term.say(str(problem))
        return 1
    except KeyboardInterrupt:
        term.say("Stopped. You can safely run the same command again.")
        return 1
    except AppError as error:
        term.say(f"The app refused this ({error.code.value}). Nothing more was done.")
        return 1
    except Exception as error:  # noqa: BLE001 - the last net: plain words, no trace
        term.say(f"Something unexpected went wrong ({type(error).__name__}).")
        term.say("Run make up, then try again; if it repeats, tell the developer.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
