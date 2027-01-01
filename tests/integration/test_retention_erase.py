"""Erasing one customer on request (T384, criterion 8): after it nothing of her name,
number, id at WhatsApp or words is in any column of any table, and nobody else loses a
row. THROWAWAY ONLY. Run as the database's owner, as `scripts/retention.py erase`."""

import json
import uuid
from collections.abc import Callable
from typing import Any

import psycopg
import pytest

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
) -> dict[str, int]:
    """What went: only the kinds that are not 0."""
    (found,) = world.sql(
        f"select private.erase_customer('{salon.business}', {id_of(contact)}, "
        f"'{phone}')"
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
    world.diary(salon, ended=20, phone=PHONE, name=NAME, answer=WORDS)
    world.diary(
        salon, ended=-5, phone=PHONE, name=NAME, answer=WORDS, status="cancelled"
    )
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
        "private.watch_pickups",
    }
    calls = world.count("public.llm_calls")
    counts = {
        "contacts": 1,
        "chats": 2,
        "messages": 9,
        "bookings": 1,
        "diary_appointments": 2,
        "messages_taken": 3,
        "leads": 3,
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
