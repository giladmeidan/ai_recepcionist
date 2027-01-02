"""Erasing one customer on request (T384, criterion 8): after it nothing of her name,
number, id at WhatsApp or words is in any column of any table, and nobody else loses a
row. THROWAWAY ONLY. Run as the database's owner, as `scripts/retention.py erase`."""

import json
import uuid
from collections.abc import Callable
from typing import Any

import psycopg
import pytest

from tests.integration.test_large_tables import connection
from tests.integration.test_retention import principal_db, rows, sizes, world
from tests.support.retention_world import Customer, Salon, World, ago, id_of
from tests.support.throwaway_db import JobPrincipal, login_connection

__all__ = ["principal_db", "world"]

NAME = "Rina-Planted-Name"
PHONE = "+972509999123"
WORDS = "planted-words-secret"


def erase(
    world: World,
    salon: Salon,
    phone: str = PHONE,
    contact: uuid.UUID | None = None,
    calendar_cancelled: bool = False,
) -> dict[str, int]:
    """What went: only the kinds that are not 0."""
    (found,) = world.sql(
        f"select private.erase_customer('{salon.business}', {id_of(contact)}, "
        f"'{phone}'{', true' if calendar_cancelled else ''})"
    )
    counts: dict[str, int] = json.loads(found)
    return {kind: number for kind, number in counts.items() if number}


def refused(world: World, salon: Salon, code: str, *args: Any) -> None:
    before = rows(world, salon)
    with pytest.raises(AssertionError, match=f"SQLSTATE: {code}"):
        erase(world, salon, *args)
    assert rows(world, salon) == before


def holding(world: World, *needles: str) -> set[str]:
    """Every table of our schemas with a row whose text, in any column, holds one."""
    tables = world.sql(
        "select format('%I.%I', table_schema, table_name) "
        "from information_schema.tables where table_type = 'BASE TABLE' "
        "and table_schema in ('public', 'private', 'procrastinate')"
    )
    assert len(tables) > 50
    like = " or ".join(f"t::text like '%{needle}%'" for needle in needles)
    return {t for t in tables if world.count(f"{t} t", like)}


def her(world: World, salon: Salon) -> Customer:
    """A customer with everything a customer can leave, old and of this morning."""
    customer = world.customer(salon, phone=PHONE, days=400)
    made = world.chat(salon, customer, days=300, words=WORDS, name=NAME)
    world.chat(salon, customer, days=0.1, words=WORDS, name=NAME)
    world.booking(salon, customer=customer, chat=made, ended=290, name=NAME)
    world.booking(salon, phone=PHONE, ended=280, name=NAME)  # of no contact
    world.diary(salon, ended=20, phone=PHONE, name=NAME, answer=WORDS)
    world.diary(
        salon, ended=-5, phone=PHONE, name=NAME, answer=WORDS, status="cancelled"
    )
    world.waits(salon, phone=PHONE, name=NAME)
    world.waits(salon, phone=PHONE, name=NAME, last=-1)
    world.message(salon, customer, days=0.05, body=WORDS)
    world.block(salon, customer, closed=True)
    world.sql(
        "insert into private.watch_pickups (business_id, contact_id, message_id, "
        f"attempts) values ('{salon.business}', '{customer.id}', "
        f"'{uuid.uuid4()}', 1)"
    )
    # Her number, left in somebody else's chat and in a practice chat.
    world.chat(salon, world.customer(salon), days=9, name=NAME, phone=PHONE)
    return customer


def test_nothing_of_her_is_left_in_any_column_and_the_log_says_only_how_much(
    world: World,
) -> None:
    salon = world.salon()
    customer = her(world, salon)
    needles = (NAME, PHONE, PHONE[1:], WORDS, customer.user_id, str(customer.id))
    found = holding(world, *needles)
    assert found == {
        "public.contacts",
        "public.contact_identities",
        "public.contact_blocks",
        "public.conversations",
        "public.conversation_events",
        "public.channel_messages",
        "public.messages_taken",
        "public.leads",
        "public.handoffs",
        "public.staff_replies",
        "public.bookings",
        "public.diary_appointments",
        "public.diary_waitlist",
        "private.watch_pickups",
    }
    calls = world.count("public.llm_calls")
    counts = {
        "contacts": 1,
        "chats": 2,
        "messages": 9,
        "bookings": 2,
        "diary_appointments": 2,
        "messages_taken": 3,
        "leads": 3,
        "waitlist": 2,
    }
    assert erase(world, salon) == counts  # the switch is off: a request does not wait
    assert holding(world, *needles) == set()
    assert world.count("public.llm_calls") == calls
    # Her friend's chat is there, without what was left with her number.
    assert (
        sizes(world, salon).items()
        >= {
            "conversations": 1,
            "conversation_events": 2,
            "channel_messages": 4,
            "handoffs": 1,
        }.items()
    )
    log = world.sql(
        "select actor_user_id is null, target_type, target_id = business_id, payload "
        "from public.audit_events where action = 'customer.erased'"
    )
    assert len(log) == 1 and log[0].startswith("t|business|t|")
    written = json.loads(log[0].removeprefix("t|business|t|"))
    assert {k: v for k, v in written.items() if v} == counts
    # Again: nobody, nothing, and no second line in the log.
    assert erase(world, salon) == {}
    assert world.count("public.audit_events", "action = 'customer.erased'") == 1


def test_the_same_number_at_another_salon_and_everybody_else_keep_every_row(
    world: World,
) -> None:
    salon, other = world.salon(), world.salon()
    her(world, salon)
    theirs = her(world, other)
    before = rows(world, other)
    # The id of a contact of another salon finds nobody here.
    refused(world, salon, "22023", PHONE, theirs.id)
    erase(world, salon)
    assert rows(world, other) == before


def test_a_customer_with_no_number_is_erased_by_her_id_and_a_wrong_one_is_refused(
    world: World,
) -> None:
    salon = world.salon()
    customer = world.customer(salon, phone=None)
    world.chat(salon, customer, days=3, words=WORDS)
    other = world.customer(salon)
    refused(world, salon, "22023", PHONE, other.id)  # she has another number
    for wrong in ("0509999123", "", "+0", "+9725' or true --"):
        with pytest.raises(AssertionError, match="SQLSTATE: 22023"):
            erase(world, salon, wrong.replace("'", "''"))
    assert erase(world, salon, PHONE, customer.id)["chats"] == 1
    assert holding(world, WORDS, customer.user_id) == set()
    assert world.sql("select id from public.contacts") == [str(other.id)]


OTHER = "+972507777123"


@pytest.mark.parametrize("has_number", [True, False])
def test_what_she_booked_with_another_number_goes_and_is_said(
    has_number: bool, world: World
) -> None:
    """She changed her number, or WhatsApp gave none and she typed two."""
    salon = world.salon()
    customer = world.customer(salon, phone=PHONE if has_number else None)
    chat = world.chat(salon, customer, days=30, words=WORDS, name=NAME, phone=OTHER)
    world.booking(
        salon,
        customer=customer,
        chat=chat,
        phone=OTHER,
        ended=20,
        made=30,
        name=NAME,
        provider="diary",
    )
    world.diary(salon, phone=OTHER, ended=20, made=30, name=NAME, answer=WORDS)
    # Left in a friend's chat with that number: hers, or her daughter's, who knows.
    friend = world.chat(salon, world.customer(salon), days=9, name=NAME, phone=OTHER)
    went = erase(world, salon, PHONE, customer.id)
    assert (went["bookings"], went["diary_appointments"]) == (1, 1)
    assert went["other_numbers"] == 1
    needles = (NAME, PHONE[1:], OTHER[1:], WORDS, customer.user_id, str(customer.id))
    assert holding(world, *needles) == {"public.leads", "public.messages_taken"}
    # It was hers: once more, with that number.
    again = erase(world, salon, OTHER)
    assert again == {"leads": 1, "messages_taken": 1}
    assert holding(world, *needles) == set()
    assert world.sql("select id from public.conversations") == [str(friend)]


def test_an_appointment_with_that_number_that_she_did_not_book_stays(
    world: World,
) -> None:
    """Her daughter's own, two minutes later, and one that staff added."""
    salon = world.salon()
    hers, daughter = world.customer(salon, phone=PHONE), world.customer(salon)
    minute = 1 / 1440
    kept: list[uuid.UUID] = []
    for customer, made in ((hers, 3.0), (daughter, 3.0 - 2 * minute)):
        world.booking(
            salon,
            customer=customer,
            chat=world.chat(salon, customer, days=3),
            phone=OTHER,
            ended=1,
            made=made - minute / 60,
            provider="diary",
        )
        kept.append(world.diary(salon, phone=OTHER, ended=1 + len(kept), made=made))
    kept.append(world.diary(salon, phone=OTHER, ended=-9, made=3.0, by_staff=True))
    assert erase(world, salon)["diary_appointments"] == 1
    assert set(world.sql("select id from public.diary_appointments")) == {
        str(appointment) for appointment in kept[1:]
    }
    assert world.count("public.bookings", f"contact_id = '{daughter.id}'") == 1


def test_a_booking_that_moved_here_from_google_takes_its_appointment_with_it(
    world: World,
) -> None:
    """T354: the move wrote down which event each row came from, so nothing is guessed:
    neither its age nor a booking made with that number in the hour of the move."""
    salon = world.salon()
    hers, daughter = world.customer(salon, phone=PHONE), world.customer(salon)
    booked, rows_here = [], []
    for customer, made in ((hers, 30.0), (daughter, 25.0)):
        chat = world.chat(salon, customer, days=3)
        booked.append(
            world.booking(
                salon, customer=customer, chat=chat, phone=OTHER, ended=1, made=made
            )
        )
        rows_here.append(world.diary(salon, phone=OTHER, ended=1 + len(booked), made=2))
        world.same(salon, booked[-1], rows_here[-1])
    # The daughter's row is linked to her own booking: this one of hers, made in our
    # diary as the salon moved and whose row is gone, does not take it.
    world.booking(
        salon,
        customer=hers,
        chat=world.chat(salon, hers, days=2),
        phone=OTHER,
        ended=0.5,
        made=2,
        provider="diary",
    )
    went = erase(world, salon)
    assert (went["bookings"], went["diary_appointments"]) == (2, 1)
    assert world.sql("select id from public.diary_appointments") == [str(rows_here[1])]
    assert world.sql("select id from public.bookings") == [str(booked[1])]
    assert world.sql("select appointment_id from public.diary_copies") == [
        str(rows_here[1])
    ]


def test_a_booking_that_is_one_row_for_certain_takes_no_other(world: World) -> None:
    """Hers was copied to Google, so its row is known. A second one with that number of
    the same hour is somebody's whose booking row is not there: it stays."""
    salon = world.salon()
    hers = world.customer(salon, phone=PHONE)
    booking = world.booking(
        salon,
        customer=hers,
        chat=world.chat(salon, hers, days=3),
        phone=OTHER,
        ended=1,
        made=3,
        provider="diary",
    )
    mine = world.diary(salon, phone=OTHER, ended=1, made=3)
    world.same(salon, booking, mine)
    other = world.diary(salon, phone=OTHER, ended=2, made=3)
    assert erase(world, salon)["diary_appointments"] == 1
    assert world.sql("select id from public.diary_appointments") == [str(other)]


def test_back_on_google_she_is_erased_once_it_was_cancelled_there(world: World) -> None:
    """T354: a copied appointment ahead stands in our diary too, where nobody can
    cancel it any more. Google is the record, so the owner says that it was."""
    salon = world.salon()
    customer = world.customer(salon, phone=PHONE)
    chat = world.chat(salon, customer, days=3)
    ours = world.booking(
        salon, customer=customer, chat=chat, ended=-5, made=3, provider="diary"
    )
    world.same(salon, ours, world.diary(salon, phone=PHONE, ended=-5, made=3))
    world.diary(salon, phone=PHONE, ended=-6, made=3, by_staff=True)
    world.books_in(salon, "own")
    for said in (False, True):  # in our diary the diary's own word counts
        refused(world, salon, "55000", PHONE, None, said)
    world.books_in(salon, "google")
    refused(world, salon, "55000")
    with pytest.raises(AssertionError, match="outside calendar(.|\n)*--calendar-canc"):
        erase(world, salon)
    went = erase(world, salon, calendar_cancelled=True)
    assert (went["bookings"], went["diary_appointments"]) == (1, 2)
    assert world.count("public.diary_appointments") == 0


def test_a_copy_in_google_of_what_was_cancelled_here_is_said_before_she_is_erased(
    world: World,
) -> None:
    """T354: copied to Google, ours again, then cancelled here. Its link is the only way
    to that event, and it goes with the appointment."""
    salon = world.salon()
    world.books_in(salon, "own")
    customer = world.customer(salon, phone=PHONE)
    chat = world.chat(salon, customer, days=3)
    ours = world.booking(
        salon, customer=customer, chat=chat, ended=-5, made=3, provider="diary"
    )
    row = world.diary(salon, phone=PHONE, ended=-5, made=3)
    world.sql(
        f"update public.diary_appointments set status = 'cancelled' where id = '{row}'"
    )
    world.same(salon, ours, row)
    refused(world, salon, "55000")
    with pytest.raises(AssertionError, match="outside calendar(.|\n)*--calendar-canc"):
        erase(world, salon)
    assert erase(world, salon, calendar_cancelled=True)["diary_appointments"] == 1
    assert world.count("public.diary_copies") == 0


def test_an_appointment_that_was_cancelled_in_an_outside_calendar_is_hers_to_say(
    world: World,
) -> None:
    """Nothing tells us that it was. Of our own diary we know, so it stays refused."""
    salon = world.salon()
    world.books_in(salon, "own")
    customer = world.customer(salon, phone=PHONE)
    chat = world.chat(salon, customer, days=3)
    world.booking(salon, customer=customer, chat=chat, ended=-20, made=3)
    refused(world, salon, "55000")
    with pytest.raises(AssertionError, match="outside calendar(.|\n)*--calendar-canc"):
        erase(world, salon)
    ours = world.diary(salon, phone=PHONE, ended=-5, made=2)
    refused(world, salon, "55000", PHONE, None, True)
    world.sql(
        f"update public.diary_appointments set status = 'cancelled' where id = '{ours}'"
    )
    assert erase(world, salon, calendar_cancelled=True)["bookings"] == 1
    assert world.count("public.bookings") == 0


def test_two_contacts_with_her_number_both_go(world: World) -> None:
    salon = world.salon()
    for _ in range(2):
        world.chat(salon, world.customer(salon, phone=PHONE), days=3)
    assert erase(world, salon)["contacts"] == 2


def test_a_message_she_and_no_other_chat_named_goes_whatever_its_age(
    world: World,
) -> None:
    salon = world.salon()
    customer = world.customer(salon, phone=PHONE, days=0.1)
    world.chat(salon, customer, days=0.01, words=WORDS)
    assert erase(world, salon)["messages"] == 4
    assert holding(world, WORDS) == set()


def test_she_is_refused_while_an_appointment_is_to_come_or_she_is_blocked(
    world: World,
) -> None:
    salon = world.salon()
    customer = world.customer(salon, phone=PHONE)
    chat = world.chat(salon, customer, days=3)
    daughter = "+972501112222"
    cases: dict[str, Callable[[], object]] = {
        "in Google": lambda: world.booking(
            salon, customer=customer, chat=chat, ended=-1, made=3
        ),
        "by her number alone": lambda: world.booking(
            salon, phone=PHONE, ended=-1, made=3
        ),
        "booked by her for another number": lambda: world.booking(
            salon, customer=customer, chat=chat, phone=daughter, ended=-1, made=3
        ),
        "in our diary": lambda: world.diary(salon, phone=PHONE, ended=-1, made=3),
    }
    for case, make in cases.items():
        make()
        refused(world, salon, "55000")
        assert case
        world.sql("delete from public.bookings; delete from public.diary_appointments")
    # Booked in our diary by her for her daughter, then moved to a later day.
    world.booking(
        salon,
        customer=customer,
        chat=chat,
        phone=daughter,
        ended=1,
        made=3,
        provider="diary",
    )
    moved = world.diary(salon, phone=daughter, ended=-4, made=3)
    refused(world, salon, "55000")
    world.sql(
        "update public.diary_appointments set status = 'cancelled' "
        f"where id = '{moved}'"
    )
    world.block(salon, customer, closed=False)
    refused(world, salon, "55000")
    world.sql(
        f"update public.contact_blocks set unblocked_at = {ago(0)}, "
        f"unblocked_by = '{world.owner}'"
    )
    assert erase(world, salon)["contacts"] == 1


def test_it_never_waits_for_a_customer_who_is_being_answered(
    world: World, principal_db: tuple[str, JobPrincipal]
) -> None:
    salon = world.salon()
    customer = world.customer(salon, phone=PHONE)
    world.chat(salon, customer, days=3)
    key = f"{salon.business}:whatsapp:{customer.user_id}"
    with login_connection(*principal_db) as busy:
        busy.execute(
            "select pg_advisory_xact_lock(hashtext('contacts.identity'), hashtext(%s))",
            (key,),
        )
        refused(world, salon, "55P03")
        busy.rollback()
    world.booking(salon, phone=PHONE, ended=9)
    world.diary(salon, phone=PHONE, ended=9)
    world.waits(salon, phone=PHONE)
    for table in (
        "contacts",
        "conversations",
        "bookings",
        "diary_appointments",
        "diary_waitlist",
    ):
        with connection(world.database) as busy:
            busy.execute(f"select from public.{table} for update".encode())
            with pytest.raises(AssertionError, match="could not obtain lock"):
                world.sql(
                    "set lock_timeout = '2s'; select private.erase_customer("
                    f"'{salon.business}', null, '{PHONE}')"
                )
    assert erase(world, salon)["contacts"] == 1


def test_no_role_of_ours_may_erase_anybody(
    world: World, principal_db: tuple[str, JobPrincipal]
) -> None:
    salon = world.salon()
    statement = f"select private.erase_customer('{salon.business}', null, '{PHONE}')"
    principal = principal_db[1]
    for api, role in ((False, None), (False, principal.role), (True, "authenticated")):
        with login_connection(*principal_db, api=api) as connection:
            if role:
                connection.execute(f"set role {role}")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute(statement)
