"""`scripts/retention.py` on a real database (T384): the report's counts, the switch on
and off, and one customer erased, with no name or number printed. THROWAWAY ONLY: the
script opens the throwaway database by the address of its owner."""

import importlib
from typing import Any

import pytest
from aibos_api.core.settings import Settings

from tests.integration.test_retention import principal_db, world
from tests.integration.test_retention_erase import NAME, PHONE, WORDS, her, holding
from tests.support.retention_world import World
from tests.support.whatsapp_sim_script import load_sim

__all__ = ["principal_db", "world"]

load_sim()  # puts the scripts folder on the path
script: Any = importlib.import_module("retention")


def run(
    world: World,
    settings: Settings,
    *argv: str,
    answers: tuple[str, ...] = (),
    owner: str = "postgres:postgres",
) -> int:
    url, typed = settings.engine_url, iter(answers)
    code: int = script.main(
        argv,
        environ={
            "RETENTION_ADMIN_DATABASE_URL": (
                f"postgresql://{owner}@{url.host}:{url.port}/{world.database}"
            )
        },
        ask=lambda _: next(typed),
    )
    return code


def test_report_on_and_off(
    world: World, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    salon, quiet = world.salon(), world.salon()
    world.chat(salon, world.customer(salon), days=500, name=NAME, words=WORDS)
    world.job(status="succeeded", days=40)
    assert run(world, settings, "report") == 0
    said = capsys.readouterr().out
    assert "Deleting old data is OFF" in said
    assert f"  {salon.business}: chats 1, contacts 1, messages 2\n" in said
    assert str(quiet.business) not in said and "Salons with nothing due: 1." in said
    assert "finished jobs 1." in said
    assert NAME not in said and WORDS not in said and "+972" not in said
    host = str(settings.engine_url.host)
    # Another database of the same host.
    assert run(world, settings, "on", answers=(f"{host}/postgres",)) == 1
    assert world.count("private.retention_switch") == 0
    here = f"{host}/{world.database}"
    assert run(world, settings, "on", answers=(here,)) == 0
    assert run(world, settings, "on", answers=(here,)) == 0  # on already
    assert world.count("private.retention_switch") == 1
    assert "ON since" in capsys.readouterr().out
    assert run(world, settings, "off") == 0
    assert world.count("private.retention_switch") == 0
    assert world.count("public.conversations") == 1  # the script deletes nothing


def test_one_customer_is_erased_and_a_refusal_says_why(
    world: World, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    salon = world.salon()
    customer = her(world, salon)
    world.block(salon, customer, closed=False)
    command = ("erase", "--business", str(salon.business))
    assert run(world, settings, *command, answers=(PHONE,)) == 1
    assert "she is blocked: unblock her first" in capsys.readouterr().out
    assert holding(world, NAME)
    world.sql("delete from public.contact_blocks")
    assert run(world, settings, *command, answers=(PHONE, "no")) == 1
    assert holding(world, NAME)
    assert run(world, settings, *command, answers=(PHONE, "erase")) == 0
    assert holding(world, NAME, PHONE, WORDS, customer.user_id) == set()
    said = capsys.readouterr().out
    assert "Erased: " in said and "Not reached: " in said
    assert NAME not in said and PHONE[1:] not in said


def test_a_booking_in_an_outside_calendar_is_erased_once_the_owner_says_so(
    world: World, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    salon = world.salon()
    old = "+972507777123"
    customer = world.customer(salon, phone=PHONE)
    chat = world.chat(salon, customer, days=3)
    world.booking(salon, customer=customer, chat=chat, phone=old, ended=-20, made=3)
    command = ("erase", "--business", str(salon.business))
    assert run(world, settings, *command, answers=(PHONE, "erase")) == 1
    said = capsys.readouterr().out
    assert "in an outside calendar. Cancel it there" in said
    flag = said.split()[-1].rstrip(".")
    assert run(world, settings, *command, flag, answers=(PHONE, "erase")) == 0
    said = capsys.readouterr().out
    assert said.count("Other numbers on her bookings: 1.") == 2
    assert old[1:] not in said and world.count("public.bookings") == 0


def test_a_role_that_is_not_the_owner_may_do_none_of_it(
    world: World, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    url = settings.engine_url
    api = f"{url.username}:{url.password}"
    for argv in (("report",), ("off",)):
        assert run(world, settings, *argv, owner=api) == 1
    assert capsys.readouterr().out.count("only the database's owner may do this") == 2
