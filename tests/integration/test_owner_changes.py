"""The owner's path and its undo (T201 step 2), through HTTP on a throwaway database.

The T102 routes answer as before: that is `test_brain_routes.py`, unchanged. Here: what
a save leaves in `proposals`, what an undo puts back, and when it refuses. "The Brain is
what it was" is checked on the bytes a publish would store (`compile_document`), which
hold every fact with its id and its source. What the table itself refuses is
`test_proposals.py`'s; a wrong business is the tenant-isolation suite's."""

import asyncio
import json
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.modules.brain import writes
from aibos_api.modules.brain.models import PolicyTopic, WeeklyHoursData
from aibos_api.modules.brain.service import read_brain
from aibos_api.modules.identity.businesses import get_business
from aibos_api.modules.proposals import owner
from aibos_api.modules.snapshots.compiler import compile_document
from aibos_api.modules.snapshots.document import BusinessFacts
from sqlalchemy.exc import IntegrityError

from tests.integration.test_brain import (
    BRAIN_TABLES,
    CONFIGURATION_TABLE,
    scope,
    sessions,
)
from tests.integration.test_brain_routes import (
    Json,
    Salon,
    day,
    http,
    policy,
    race,
    refused,
    salon,
)
from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.integration.test_snapshots import state
from tests.support.publishable import complete_critical_facts, publish_over_http
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t201o_"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t201o_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


# --- helpers --------------------------------------------------------------------------


def fill(salon: Salon) -> None:
    """One or more rows of every kind, all approved from the website: an undo must give
    that source back, not only the values."""
    topics = ", ".join(f"'{topic.value}'" for topic in list(PolicyTopic)[:-1])
    for table, columns, rows in (
        ("business_locations", "city, phone", "values ('חיפה', '04-1')"),
        ("preferences", "tone, languages", "values ('חם', array['he', 'en'])"),
        (
            "business_hours",
            "weekday, opens_at, closes_at",
            "select d, time '09:00', time '17:00' from unnest(array[0, 1, 5]) d",
        ),
        ("business_hours", "on_date, is_closed", "values (date '2027-04-22', true)"),
        (
            "services",
            "name, price_kind, price_amount",
            "values ('תספורת', 'fixed', 120)",
        ),
        ("employees", "name, role", "values ('דנה', 'מעצבת')"),
        ("faqs", "question, answer", "values ('יש חניה?', 'כן')"),
        # Every topic but the last one.
        (
            "policies",
            "topic, statement",
            f"select t, repeat('א', 1000) from unnest(array[{topics}]) t",
        ),
    ):
        salon.target.sql(
            f"insert into public.{table} (business_id, source, {columns}) "
            f"select '{salon.id}', 'website', r.* from ({rows}) r"
        )


async def compiled(salon: Salon, sessions: SessionFactory) -> str:
    """The bytes a publish would store now."""
    async with scope(sessions, salon.user.id) as session:
        view = await get_business(session, salon.id)
        brain = await read_brain(session, salon.id)
    facts = BusinessFacts(
        name=view.name, category=view.category, time_zone=view.time_zone
    )
    return compile_document(facts, brain).text


def proposals(salon: Salon) -> list[Json]:
    """The rows, oldest first."""
    return [
        json.loads(line)
        for line in salon.target.sql(
            "select to_jsonb(p) from public.proposals p "
            f"where business_id = '{salon.id}' order by created_at, id"
        )
    ]


def newest_change(salon: Salon) -> str:
    return str(proposals(salon)[-1]["change_id"])


def everything(salon: Salon) -> Any:
    """All that a save or an undo may write."""
    tables = (*BRAIN_TABLES, CONFIGURATION_TABLE, "proposals")
    return [salon.rows(table) for table in tables], salon.events()


def entries(brain: Json) -> dict[Any, Json]:
    """Every entry of `GET /brain`, by its id, or by its kind where it has none."""
    found: dict[Any, Json] = {
        e["id"]: e
        for name in ("hours", "services", "employees", "policies", "faqs")
        for e in brain[name]
    }
    for name in ("location", "preferences"):
        if brain[name] is not None:
            found[name] = brain[name]
    return found


async def undo(salon: Salon, change: str, *, ok: int | None = None) -> httpx.Response:
    return await salon.call("POST", f"/brain/changes/{change}/undo", ok=ok)


def why(response: httpx.Response) -> str:
    status, code, details = refused(response)
    assert (status, code) == (409, "undo_refused")
    ((loc, reason),) = details
    assert loc == []
    return reason


# --- a save and its undo --------------------------------------------------------------

Call = tuple[str, str, Json | None]
WEEK = [day(0), day(1, opens_at="10:00", closes_at="17:00"), day(6, is_closed=True)]
POLICIES = [policy(topic.value, "ב" * 1000) for topic in PolicyTopic]


def entry(brain: Json, name: str) -> str:
    """The id of the list's one entry (the dated day, for the hours)."""
    (found,) = [e["id"] for e in brain[name] if e.get("weekday") is None]
    return str(found)


# What is saved, given the Brain as it was, and what it does to the rows it changes: a
# `+` is a new row, a `-` a deleted one, a `~` an edit.
SAVES: dict[str, tuple[Callable[[Json], Call], str]] = {
    "edit a service": (
        lambda b: (
            "PUT",
            f"/brain/services/{entry(b, 'services')}",
            {"name": "תספורת אישה", "duration_minutes": 45},
        ),
        "~",
    ),
    "edit an employee": (
        lambda b: (
            "PUT",
            f"/brain/employees/{entry(b, 'employees')}",
            {"name": "דנית"},
        ),
        "~",
    ),
    "edit a question": (
        lambda b: (
            "PUT",
            f"/brain/faqs/{entry(b, 'faqs')}",
            {"question": "יש חניה?", "answer": "ברחוב"},
        ),
        "~",
    ),
    "move a date": (
        lambda b: (
            "PUT",
            f"/brain/hours/{entry(b, 'hours')}",
            {"on_date": "2027-04-23", "opens_at": "09:00", "closes_at": "12:00"},
        ),
        "~",
    ),
    "add a service": (
        lambda b: (
            "POST",
            "/brain/services",
            {"name": "צבע", "price_kind": "from", "price_amount": "250.50"},
        ),
        "+",
    ),
    "add a date": (
        lambda b: (
            "POST",
            "/brain/hours",
            {"on_date": "2027-05-01", "is_closed": True},
        ),
        "+",
    ),
    "delete a service": (
        lambda b: ("DELETE", f"/brain/services/{entry(b, 'services')}", None),
        "-",
    ),
    "delete an employee": (
        lambda b: ("DELETE", f"/brain/employees/{entry(b, 'employees')}", None),
        "-",
    ),
    "delete a question": (
        lambda b: ("DELETE", f"/brain/faqs/{entry(b, 'faqs')}", None),
        "-",
    ),
    "delete a date": (
        lambda b: ("DELETE", f"/brain/hours/{entry(b, 'hours')}", None),
        "-",
    ),
    "the contact": (lambda b: ("PUT", "/brain/location", {"city": "אילת"}), "~"),
    "the preferences": (lambda b: ("PUT", "/brain/preferences", {}), "~"),
    # One day the same, one changed, one gone, one new; the dated day is not part of it.
    "the week": (lambda b: ("PUT", "/brain/weekly-hours", {"days": WEEK}), "-~+"),
    # All twelve, each as long as it may be: the most one save writes.
    "the policies": (
        lambda b: ("PUT", "/brain/policies", {"policies": POLICIES}),
        "~" * 11 + "+",
    ),
}
ACTIONS = {
    "+": "brain_entry.created",
    "~": "brain_entry.updated",
    "-": "brain_entry.deleted",
}


@pytest.mark.parametrize("name", SAVES)
async def test_a_save_leaves_one_row_per_changed_entry_and_its_undo_puts_all_back(
    salon: Salon, sessions: SessionFactory, name: str
) -> None:
    fill(salon)
    brain, bytes_before = await salon.brain(), await compiled(salon, sessions)
    make, signs = SAVES[name]
    method, path, body = make(brain)
    saved = await salon.call(method, path, body)
    assert saved.status_code in (200, 201, 204), saved.text
    was, now = entries(brain), entries(await salon.brain())
    rows = proposals(salon)
    # The same number of rows as of audit events, and each says what the Brain said.
    assert sorted(a for a, _ in salon.events()) == sorted(ACTIONS[s] for s in signs)
    assert len(rows) == len(signs)
    assert len({row["change_id"] for row in rows}) == 1
    me = str(salon.user.id)
    changed = set()
    for row in rows:
        key = row["entry_id"] or row["kind"]
        changed.add(key)
        assert (row["before"], row["after"]) == (was.get(key), now.get(key))
        assert row["before"] is None or row["before"]["source"] == "website"
        assert row["after"] is None or row["after"]["source"] == "owner"
        assert (row["status"], row["source"]) == ("approved", "owner")
        assert (row["created_by"], row["decided_by"]) == (me, me)
        assert row["match_key"] is not None and row["suggested"] is None
    # Every other entry is as it was, `updated_at` and source too.
    assert {k: v for k, v in was.items() if k not in changed} == {
        k: v for k, v in now.items() if k not in changed
    }
    if method == "PUT":  # the same again is no change: no row of any kind
        left = everything(salon)
        await salon.call(method, path, body, ok=200)
        assert everything(salon) == left

    events = len(salon.events())
    assert (await undo(salon, rows[0]["change_id"], ok=204)).content == b""
    assert await compiled(salon, sessions) == bytes_before
    after = proposals(salon)
    assert len(after) == len(rows)  # an undo leaves no row of its own
    for old, new in zip(rows, after, strict=True):
        assert (new["status"], new["decided_by"]) == ("undone", me)
        assert new["decided_at"] > old["decided_at"]
        same = old.keys() - {"status", "decided_at", "decided_by"}
        assert {k: new[k] for k in same} == {k: old[k] for k in same}
    # The entries' own events, deletes first and inserts last, then the undo's.
    opposite = signs.translate(str.maketrans("+-", "-+"))
    *entry_events, last = salon.events()[events:]
    assert [a for a, _ in entry_events] == [
        ACTIONS[s] for s in sorted(opposite, key="-~+".index)
    ]
    assert last == (
        "brain_change.undone",
        {"kind": rows[0]["kind"], "entries": len(rows)},
    )
    # Undone is undone.
    left = everything(salon)
    assert why(await undo(salon, rows[0]["change_id"])) == "already_undone"
    assert everything(salon) == left


async def test_the_first_contact_and_preferences_are_undone_to_nothing(
    salon: Salon,
) -> None:
    for path, body in (("location", {"city": "חיפה"}), ("preferences", {"tone": "חם"})):
        await salon.call("PUT", f"/brain/{path}", body, ok=200)
        await undo(salon, newest_change(salon), ok=204)
        assert (await salon.brain())[path] is None


async def test_a_save_that_changes_nothing_keeps_the_source(salon: Salon) -> None:
    fill(salon)
    brain = await salon.brain()
    fields = {
        "name": "תספורת",
        "price_kind": "fixed",
        "price_amount": "120",
    }
    before = everything(salon)
    await salon.call(
        "PUT", f"/brain/services/{entry(brain, 'services')}", fields, ok=200
    )
    await salon.call(
        "PUT", "/brain/location", {"city": "חיפה", "phone": "04-1"}, ok=200
    )
    assert everything(salon) == before
    assert proposals(salon) == []


async def test_changes_are_undone_newest_first(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    one = f"/brain/services/{entry(await salon.brain(), 'services')}"
    seen, changes = [await compiled(salon, sessions)], []
    for minutes in (30, 45):
        await salon.call("PUT", one, {"name": "א", "duration_minutes": minutes}, ok=200)
        seen.append(await compiled(salon, sessions))
        changes.append(newest_change(salon))
    left = everything(salon)
    assert why(await undo(salon, changes[0])) == "changed_again"
    assert everything(salon) == left
    for change, expected in ((changes[1], seen[1]), (changes[0], seen[0])):
        await undo(salon, change, ok=204)
        assert await compiled(salon, sessions) == expected


async def test_an_undo_after_a_publish_leaves_the_live_version_as_it_is(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    complete_critical_facts(salon.target, salon.id)
    location = {"city": "אילת", "phone": "04-1"}  # a save replaces the whole row
    await salon.call("PUT", "/brain/location", location, ok=200)
    await publish_over_http(salon.call, simulated=salon.simulate, ok=200)
    before = state(salon.target, salon.id)
    await undo(salon, newest_change(salon), ok=204)
    assert (await salon.brain())["location"]["city"] == "חיפה"
    assert state(salon.target, salon.id) == before


async def test_a_row_from_before_the_text_rules_comes_back_as_it_was(
    salon: Salon, sessions: SessionFactory
) -> None:
    """The models would refuse to write these; an undo does not ask them."""
    salon.add_rows("services", "name, description", "'a' || chr(27) || 'b', 'x'", 1)
    salon.add_rows("services", "name", "chr(8203)", 1)
    before = await compiled(salon, sessions)
    changes = []
    for service in (await salon.brain())["services"]:
        one = f"/brain/services/{service['id']}"
        edit = service["description"] is not None
        await salon.call(
            *(("PUT", one, {"name": "צבע"}) if edit else ("DELETE", one, None))
        )
        changes.append(newest_change(salon))
    for change in changes:
        await undo(salon, change, ok=204)
    assert await compiled(salon, sessions) == before


async def test_a_day_of_a_full_list_comes_back_because_deletes_go_first(
    salon: Salon, sessions: SessionFactory
) -> None:
    salon.add_rows(
        "business_hours", "on_date, is_closed", "date '2030-01-01' + g, true", 99
    )
    await salon.call("PUT", "/brain/weekly-hours", {"days": [day(1)]}, ok=200)
    before = await compiled(salon, sessions)
    await salon.call("PUT", "/brain/weekly-hours", {"days": [day(0)]}, ok=200)
    await undo(salon, newest_change(salon), ok=204)
    assert await compiled(salon, sessions) == before


# --- when an undo is refused ----------------------------------------------------------


async def test_a_change_that_cannot_be_undone_says_why_and_writes_nothing(
    salon: Salon,
) -> None:
    fill(salon)
    brain = await salon.brain()
    service = f"/brain/services/{entry(brain, 'services')}"
    employee = f"/brain/employees/{entry(brain, 'employees')}"

    async def refused_undo(change: str) -> str:
        before = everything(salon)
        reason = why(await undo(salon, change))
        assert everything(salon) == before
        return reason

    # The same values, but somebody else stands behind them now.
    await salon.call("PUT", service, {"name": "תספורת"}, ok=200)
    change = newest_change(salon)
    of_this = f"where business_id = '{salon.id}'"
    salon.target.sql(f"update public.services set source = 'file' {of_this}")
    assert await refused_undo(change) == "changed_again"
    salon.target.sql(f"update public.services set source = 'owner' {of_this}")
    # The old name is another entry's, after a rename and after a delete.
    await salon.call("PUT", service, {"name": "אחר"}, ok=200)
    renamed = newest_change(salon)
    await salon.call("POST", "/brain/services", {"name": "תספורת"}, ok=201)
    assert await refused_undo(renamed) == "key_taken"
    await salon.call("DELETE", service, ok=204)
    assert await refused_undo(renamed) == "changed_again"  # the entry is gone
    deleted = newest_change(salon)
    await salon.call("POST", "/brain/services", {"name": "אחר"}, ok=201)
    assert await refused_undo(deleted) == "key_taken"
    # One day of the week was changed again: the whole week stays.
    await salon.call("PUT", "/brain/weekly-hours", {"days": WEEK}, ok=200)
    week = newest_change(salon)
    later = [*WEEK[:2], day(6, opens_at="20:00", closes_at="23:00")]
    await salon.call("PUT", "/brain/weekly-hours", {"days": later}, ok=200)
    assert await refused_undo(week) == "changed_again"
    # The entry's place was taken.
    salon.add_rows("employees", "name", "'עובדת ' || g", 49)
    await salon.call("DELETE", employee, ok=204)
    gone = newest_change(salon)
    await salon.call("POST", "/brain/employees", {"name": "חדשה"}, ok=201)
    assert await refused_undo(gone) == "list_full"


async def test_a_change_of_the_owners_other_business_is_not_found(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers
) -> None:
    """Row-Level Security lets this user see both, so it is the service's own filter."""
    a = Salon(http, throwaway, auth_users[0], "owner")
    b = Salon(http, throwaway, auth_users[0], "owner")
    for one in (a, b):
        await one.call("PUT", "/brain/location", {"city": "חיפה"}, ok=200)
    before = (everything(a), everything(b))
    for change in (newest_change(b), str(uuid.uuid4())):
        assert refused(await undo(a, change)) == (404, "not_found", [])
    assert (everything(a), everything(b)) == before


async def test_the_owner_and_an_administrator_undo_each_others_changes_nobody_else_does(
    salon: Salon, auth_users: AuthUsers
) -> None:
    boss, other = salon.user, auth_users[1]
    await salon.call("PUT", "/brain/location", {"city": "חיפה"}, ok=200)
    change = newest_change(salon)
    salon.target.sql(
        "insert into public.business_members (business_id, user_id, role) "
        f"values ('{salon.id}', '{other.id}', 'viewer')"
    )
    salon.user = other
    before = everything(salon)
    for role in ("viewer", "operator", "administrator"):
        salon.target.sql(
            f"update public.business_members set role = '{role}' "
            f"where business_id = '{salon.id}' and user_id = '{other.id}'"
        )
        if role != "administrator":
            assert refused(await undo(salon, change)) == (403, "forbidden", [])
            assert everything(salon) == before
    await undo(salon, change, ok=204)
    (row,) = proposals(salon)
    assert (row["created_by"], row["decided_by"]) == (str(boss.id), str(other.id))
    await salon.call("PUT", "/brain/location", {"city": "אילת"}, ok=200)
    salon.user = boss
    await undo(salon, newest_change(salon), ok=204)
    signed_out = await salon.http.post(
        f"/v1/businesses/{salon.id}/brain/changes/{change}/undo"
    )
    assert refused(signed_out) == (401, "unauthenticated", [])


# --- all or nothing, and one at a time ------------------------------------------------


async def test_a_save_or_an_undo_that_fails_part_way_keeps_nothing(
    salon: Salon, sessions: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a caller that catches the failure and commits: the savepoint undoes it, not
    only the rollback of a failed request."""
    fill(salon)
    await salon.call("PUT", "/brain/weekly-hours", {"days": WEEK}, ok=200)
    change = uuid.UUID(newest_change(salon))
    before = everything(salon)
    week = WeeklyHoursData.model_validate({"days": [day(2), day(3)]})

    async def no_audit(*_: Any, **__: Any) -> None:
        raise RuntimeError("the audit write failed")

    with monkeypatch.context() as patch:  # the `proposals` rows are refused
        patch.setattr(owner, "match_key", lambda *_: "x" * 601)
        async with scope(sessions, salon.user.id) as session:
            with pytest.raises(IntegrityError, match="proposals_match_key_check"):
                await owner.save_week(session, salon.id, week)
            # Only the savepoint is lost: the caller can still use its transaction.
            assert (await read_brain(session, salon.id)).hours
    assert everything(salon) == before
    # The last write of an undo is its own event: every row is put back by then.
    for module in (writes, owner):
        with monkeypatch.context() as patch:
            patch.setattr(module, "record", no_audit)
            async with scope(sessions, salon.user.id) as session:
                with pytest.raises(RuntimeError, match="audit"):
                    await owner.undo_change(session, salon.id, change)
        assert everything(salon) == before


async def test_two_undos_at_once_take_the_change_back_once(
    salon: Salon, sessions: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill(salon)
    before = await compiled(salon, sessions)
    await salon.call("PUT", "/brain/location", {"city": "אילת"}, ok=200)
    path = f"/brain/changes/{newest_change(salon)}/undo"
    first, second = await race(
        salon, monkeypatch, ("POST", path, {}), ("POST", path, None)
    )
    assert first.status_code == 204
    assert why(second) == "already_undone"
    assert await compiled(salon, sessions) == before


async def test_an_undo_waits_for_the_save_before_it_and_then_sees_it(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill(salon)
    await salon.call("PUT", "/brain/location", {"city": "אילת"}, ok=200)
    path = f"/brain/changes/{newest_change(salon)}/undo"
    saved, undone = await race(
        salon,
        monkeypatch,
        ("PUT", "/brain/location", {"city": "טבריה"}),
        ("POST", path, None),
    )
    assert saved.status_code == 200
    assert why(undone) == "changed_again"
    city = (await asyncio.wait_for(salon.brain(), 5))["location"]["city"]
    assert city == "טבריה"
