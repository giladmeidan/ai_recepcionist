"""The salon details and publish routes (T102), through HTTP on a throwaway database.

The real app, a real token, the real policies. What the services do on their own (the
text rules, the audit payloads, the publish races) is in `test_brain.py` and
`test_snapshots.py`; the wrong-business answer of every route is the tenant-isolation
suite's. Here: what a caller of each route gets, and what is in the tables afterwards.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator, Sequence
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.modules.audit.service import record
from aibos_api.modules.brain import service as brain_service
from aibos_api.modules.brain import writes as brain_writes
from aibos_api.modules.brain.models import PolicyTopic, WeeklyHoursData
from aibos_api.modules.identity import _auth_context
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.proposals import owner

from tests.integration.test_brain import counts, events, scope, sessions
from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    bearer,
    seed,
    throwaway,
)
from tests.integration.test_snapshots import fill, state, wait_for_a_waiter
from tests.support.publishable import (
    NOT_THE_DRAFT,
    Outcome,
    publish_over_http,
    run_on_draft_of,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t102_"
Json = dict[str, Any]


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t102_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
async def http(throwaway: Target) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(throwaway.settings)
    engine = create_engine(throwaway.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://t"
        ) as client:
            yield client
    finally:
        await engine.dispose()


class Salon:
    """One business, as `user` reaches it over HTTP and as `postgres` sees it."""

    def __init__(
        self, http: httpx.AsyncClient, target: Target, user: AuthUser, role: str
    ) -> None:
        (self.id,) = seed(target, Seed(user.id, role=role))
        self.http, self.target, self.user = http, target, user

    async def call(
        self, method: str, path: str, body: Any = None, *, ok: int | None = None
    ) -> httpx.Response:
        response = await self.http.request(
            method,
            f"/v1/businesses/{self.id}{path}",
            json=body,
            headers=bearer(self.user),
        )
        assert ok is None or response.status_code == ok, response.text
        return response

    async def simulate(
        self, outcomes: Sequence[Outcome] | None = None, **options: bool
    ) -> uuid.UUID:
        """A finished run of the draft as it is now (T306 D7): what the publish gate
        asks of the owner. `outcomes` and `options` as `run_on_draft`."""
        return await run_on_draft_of(
            self.target.settings, self.target.database, self.id, outcomes, **options
        )

    async def brain(self) -> Json:
        body: Json = (await self.call("GET", "/brain", ok=200)).json()
        return body

    def rows(self, table: str) -> list[str]:
        """Every row of the business, whole, so `updated_at` counts too."""
        return self.target.sql(
            f"select md5(t::text) from public.{table} t "
            f"where business_id = '{self.id}' order by 1"
        )

    def events(self) -> list[tuple[str, Any]]:
        return [(e[0], e[4]) for e in events(self.target, self.id)]

    def add_rows(self, table: str, columns: str, values: str, count: int) -> None:
        self.target.sql(
            f"insert into public.{table} (business_id, {columns}) "
            f"select '{self.id}', {values} from generate_series(1, {count}) g"
        )


async def test_the_brain_says_whether_a_calendar_is_behind_booking(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    # T301: the settings screen asks the API; the answer follows what `app.py` wired
    # (a calendar handed over or the demo calendar), never anything the browser sends.
    seen: dict[str, str] = {}
    for name, calendar in (("none", None), ("demo", FakeCalendar())):
        app = create_app(throwaway.settings, calendar=calendar)
        engine = create_engine(throwaway.settings)
        app.state.session_factory = create_session_factory(engine)
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        try:
            async with httpx.AsyncClient(
                transport=transport, base_url="http://t"
            ) as client:
                one = Salon(client, throwaway, auth_users[0], "owner")
                seen[name] = (await one.brain())["calendar"]
        finally:
            await engine.dispose()
    assert seen == {"none": "none", "demo": "demo"}


@pytest.fixture
def salon(http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers) -> Salon:
    return Salon(http, throwaway, auth_users[0], "owner")


def refused(response: httpx.Response) -> tuple[int, str, list[tuple[list[Any], str]]]:
    """The status, the code, and each detail's `loc` and `type`: what a form maps."""
    error = response.json()["error"]
    details = [(d["loc"], d["type"]) for d in error.get("details", [])]
    return response.status_code, error["code"], details


OPEN = {"opens_at": "09:00", "closes_at": "17:00"}

# The four lists: the path, the table, the smallest body, a fuller one, and the fields
# that differ between the two.
LISTS: dict[str, tuple[str, Json, Json, list[str]]] = {
    "services": (
        "services",
        {"name": "מניקור"},
        {"name": "מניקור", "price_kind": "fixed", "price_amount": "180.50"},
        ["price_kind", "price_amount"],
    ),
    "employees": (
        "employees",
        {"name": "דנה"},
        {"name": "דנה", "role": "מעצבת", "notes": "א׳ עד ה׳"},
        ["role", "notes"],
    ),
    "faqs": (
        "faqs",
        {"question": "יש חניה?", "answer": "כן"},
        {"question": "יש חניה?", "answer": "ברחוב ליד"},
        ["answer"],
    ),
    "hours": (
        "business_hours",
        {"on_date": "2027-04-22", "is_closed": True},
        {"on_date": "2027-04-22", "is_closed": True, "note": "חג"},
        ["note"],
    ),
}
KINDS = {"services": "service", "employees": "employee", "faqs": "faq"}


@pytest.mark.parametrize("path", LISTS)
async def test_a_list_entry_is_created_replaced_and_deleted_with_one_event_each(
    salon: Salon, path: str
) -> None:
    table, small, full, differing = LISTS[path]
    made = (await salon.call("POST", f"/brain/{path}", small, ok=201)).json()
    # A field that was left out is there and null: "not known".
    assert {k: made[k] for k in small} == small
    assert [made[k] for k in differing if k not in small] == [
        None for k in differing if k not in small
    ]
    assert (await salon.brain())[path] == [made]
    one = f"/brain/{path}/{made['id']}"
    changed = (await salon.call("PUT", one, full, ok=200)).json()
    assert changed["id"] == made["id"]
    assert {k: changed[k] for k in full} == full
    # The same again changes nothing and writes no event.
    before = salon.rows(table)
    assert (await salon.call("PUT", one, full, ok=200)).json() == changed
    assert salon.rows(table) == before
    # PUT replaces: a field that is left out is cleared, not kept.
    cleared = (await salon.call("PUT", one, small, ok=200)).json()
    assert {k: v for k, v in cleared.items() if k != "updated_at"} == {
        k: v for k, v in made.items() if k != "updated_at"
    }
    gone = await salon.call("DELETE", one, ok=204)
    assert gone.content == b""
    assert (await salon.brain())[path] == []
    # Gone is gone, for a second delete and for an edit.
    for method, body in (("DELETE", None), ("PUT", small)):
        assert refused(await salon.call(method, one, body)) == (404, "not_found", [])
    kind = KINDS.get(path, path)
    update = {
        "kind": kind,
        "changed": len(differing),
        "fields": "+".join(differing),
    }
    assert salon.events() == [
        ("brain_entry.created", {"kind": kind}),
        ("brain_entry.updated", update),
        ("brain_entry.updated", update),
        ("brain_entry.deleted", {"kind": kind}),
    ]


async def test_the_location_and_the_preferences_are_created_then_replaced(
    salon: Salon,
) -> None:
    empty = await salon.brain()
    assert (empty["location"], empty["preferences"]) == (None, None)
    # The path, a first body, a second one, and what the second one clears.
    cases: list[tuple[str, Json, Json, Json]] = [
        (
            "location",
            {"city": "חיפה", "phone": "04-1"},
            {"city": "חיפה"},
            {"phone": None},
        ),
        (
            "preferences",
            {"tone": "חם", "languages": ["he", "en"]},
            {},
            {"tone": None, "languages": ["he"]},
        ),
    ]
    for path, first, second, cleared in cases:
        made = (await salon.call("PUT", f"/brain/{path}", first, ok=200)).json()
        assert {k: made[k] for k in first} == first
        for _ in range(2):  # the second time nothing changes
            saved = (await salon.call("PUT", f"/brain/{path}", second, ok=200)).json()
        assert {k: saved[k] for k in cleared} == cleared
        assert (await salon.brain())[path] == saved
        update = {"kind": path, "changed": len(cleared), "fields": "+".join(cleared)}
        assert salon.events()[-2:] == [
            ("brain_entry.created", {"kind": path}),
            ("brain_entry.updated", update),
        ]
    assert len(salon.events()) == 4


async def test_a_row_that_was_stored_before_the_text_rules_still_reads(
    salon: Salon,
) -> None:
    salon.add_rows("services", "name", "'a' || chr(27) || 'b'", 1)
    assert [s["name"] for s in (await salon.brain())["services"]] == ["a\x1bb"]


# --- the two whole sets ---------------------------------------------------------------


def day(weekday: int, **fields: Any) -> Json:
    return {"weekday": weekday, **(fields or OPEN)}


def policy(topic: str, statement: str) -> Json:
    return {"topic": topic, "statement": statement}


# The path, the key of the body, the table, the unique field, the kind, a first set, a
# second one (one row the same, one changed, one gone, one new) and the changed field.
SETS: dict[str, tuple[str, str, str, str, list[Json], list[Json], str]] = {
    "week": (
        "weekly-hours",
        "days",
        "business_hours",
        "weekday",
        [day(0), day(1), day(5, opens_at="09:00", closes_at="13:00")],
        [day(0), day(1, opens_at="10:00", closes_at="17:00"), day(6, is_closed=True)],
        "opens_at",
    ),
    "policies": (
        "policies",
        "policies",
        "policies",
        "topic",
        [policy("children", "a"), policy("deposit", "a"), policy("no_show", "a")],
        [policy("children", "a"), policy("deposit", "b"), policy("refunds", "a")],
        "statement",
    ),
}


def stored(brain: Json, name: str) -> dict[Any, Json]:
    """The set as `GET /brain` shows it, by weekday or topic (no dated days)."""
    key = SETS[name][3]
    rows = brain["hours" if name == "week" else "policies"]
    return {row[key]: row for row in rows if row[key] is not None}


@pytest.mark.parametrize("name", SETS)
async def test_a_whole_set_is_saved_by_comparing_and_touches_only_what_changed(
    salon: Salon, name: str
) -> None:
    path, body, _, key, first, second, field = SETS[name]
    holiday = {"on_date": "2027-04-22", "is_closed": True}
    if name == "week":
        await salon.call("POST", "/brain/hours", holiday, ok=201)
    # Sent in any order, answered and stored by key.
    sent = {body: list(reversed(first))}
    saved = (await salon.call("PUT", f"/brain/{path}", sent, ok=200)).json()
    assert [row[key] for row in saved[body]] == [row[key] for row in first]
    before, events_before = stored(await salon.brain(), name), salon.events()
    assert list(before.values()) == saved[body]
    await salon.call("PUT", f"/brain/{path}", {body: second}, ok=200)
    brain = await salon.brain()
    after = stored(brain, name)
    same, changed, gone, new = first[0][key], first[1][key], first[2][key], second[2]
    assert set(after) == {row[key] for row in second}
    assert after[same] == before[same]  # `id` and `updated_at` too
    assert after[changed]["id"] == before[changed]["id"]
    assert after[changed][field] == second[1][field]
    assert gone not in after and {k: after[new[key]][k] for k in new} == new
    kind = "hours" if name == "week" else "policy"
    assert salon.events()[len(events_before) :] == [
        ("brain_entry.deleted", {"kind": kind}),
        ("brain_entry.updated", {"kind": kind, "changed": 1, "fields": field}),
        ("brain_entry.created", {"kind": kind}),
    ]
    # The same set again writes nothing; an empty one is "nothing is known".
    count = len(salon.events())
    await salon.call("PUT", f"/brain/{path}", {body: second}, ok=200)
    assert stored(await salon.brain(), name) == after
    assert len(salon.events()) == count
    emptied = await salon.call("PUT", f"/brain/{path}", {body: []}, ok=200)
    assert emptied.json() == {body: []}
    left = await salon.brain()
    assert stored(left, name) == {}
    if name == "week":  # the dated day is not part of the week
        assert [h["on_date"] for h in left["hours"]] == ["2027-04-22"]


@pytest.mark.parametrize("name", SETS)
async def test_a_bad_set_names_the_place_and_changes_nothing(
    salon: Salon, name: str
) -> None:
    path, body, table, key, first, second, _ = SETS[name]
    await salon.call("PUT", f"/brain/{path}", {body: first}, ok=200)
    before = (salon.rows(table), salon.events())
    where = ["body", body]
    bad: list[tuple[list[Json], list[tuple[list[Any], str]]]] = [
        # The same key twice names the second one.
        ([*second, second[0]], [([*where, 3, key], "duplicate_entry")]),
        (
            [{**second[0], "id": str(uuid.uuid4())}],
            [([*where, 0, "id"], "extra_forbidden")],
        ),
    ]
    if name == "week":
        dated = {"on_date": "2027-04-22", "is_closed": True}
        backwards = day(2, opens_at="17:00", closes_at="09:00")
        bad += [
            ([second[0], dated], [([*where, 1, key], "missing")]),
            ([second[0], backwards], [([*where, 1], "value_error")]),
            (
                [second[0], day(2, opens_at="9", closes_at="17:00")],
                [([*where, 1, "opens_at"], "value_error")],
            ),
            ([day(d) for d in (0, 1, 2, 3, 4, 5, 6, 0)], [(where, "too_long")]),
        ]
    else:
        bad += [
            (
                [second[0], policy("parking", "x")],
                [([*where, 1, key], "enum")],
            ),
            (
                [second[0], policy("deposit", "  ")],
                [([*where, 1, "statement"], "value_error")],
            ),
            ([policy("deposit", "x")] * (len(PolicyTopic) + 1), [(where, "too_long")]),
        ]
    for items, details in bad:
        answer = await salon.call("PUT", f"/brain/{path}", {body: items})
        assert refused(answer) == (422, "validation_error", details)
    assert refused(await salon.call("PUT", f"/brain/{path}", {}))[2] == [
        (where, "missing")
    ]
    assert (salon.rows(table), salon.events()) == before


async def test_an_audit_write_that_fails_keeps_nothing_of_the_set(
    salon: Salon, sessions: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the service, with a caller that catches the failure and commits: the set
    is undone by its own savepoint, not only by the rollback of a failed request."""
    path, body, table, _, first, second, _ = SETS["week"]
    await salon.call("PUT", f"/brain/{path}", {body: first}, ok=200)
    before = (salon.rows(table), salon.events())
    calls = 0

    async def fails_on_the_last(*args: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 3:
            raise RuntimeError("the audit write failed")
        await record(*args, **kwargs)

    monkeypatch.setattr(brain_writes, "record", fails_on_the_last)
    week = WeeklyHoursData.model_validate({body: second})
    async with scope(sessions, salon.user.id) as session:
        with pytest.raises(RuntimeError, match="audit"):
            await owner.save_week(session, salon.id, week)
    assert calls == 3  # two rows were written before it
    assert (salon.rows(table), salon.events()) == before


# --- two saves at once ----------------------------------------------------------------


async def race(
    salon: Salon,
    monkeypatch: pytest.MonkeyPatch,
    first: tuple[str, str, Json],
    second: tuple[str, str, Json | None],
) -> list[httpx.Response]:
    """Start `first`, stop it after its first audit event (its row is written and not
    yet committed), start `second` and go on only once it is seen waiting for the write
    lock. Without the lock nothing waits and this fails."""
    entered, release = asyncio.Event(), asyncio.Event()

    async def gated(*args: Any, **kwargs: Any) -> None:
        await record(*args, **kwargs)
        if not entered.is_set():
            entered.set()
            await release.wait()

    monkeypatch.setattr(brain_writes, "record", gated)
    one = asyncio.create_task(salon.call(*first))
    await asyncio.wait_for(entered.wait(), 5)
    two = asyncio.create_task(salon.call(*second))
    await wait_for_a_waiter(salon.target)
    release.set()
    return list(await asyncio.wait_for(asyncio.gather(one, two), 10))


@pytest.mark.parametrize("name", SETS)
async def test_two_sets_saved_at_once_both_work_and_one_whole_set_wins(
    salon: Salon, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    path, body, _, key, first, second, _ = SETS[name]
    url = f"/brain/{path}"
    answers = await race(
        salon, monkeypatch, ("PUT", url, {body: first}), ("PUT", url, {body: second})
    )
    assert [a.status_code for a in answers] == [200, 200]
    after = stored(await salon.brain(), name)
    assert list(after.values()) == answers[1].json()[body]
    assert list(after) == [row[key] for row in second]


async def test_two_first_saves_of_the_location_at_once_make_one_row(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = await race(
        salon,
        monkeypatch,
        ("PUT", "/brain/location", {"city": "חיפה"}),
        ("PUT", "/brain/location", {"city": "אילת"}),
    )
    assert [a.status_code for a in answers] == [200, 200]
    assert (await salon.brain())["location"]["city"] == "אילת"
    assert [action for action, _ in salon.events()] == [
        "brain_entry.created",
        "brain_entry.updated",
    ]


async def test_two_creates_at_once_with_one_place_left_make_one_entry(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    salon.add_rows("employees", "name", "'עובדת ' || g", 49)
    answers = await race(
        salon,
        monkeypatch,
        ("POST", "/brain/employees", {"name": "a"}),
        ("POST", "/brain/employees", {"name": "b"}),
    )
    assert answers[0].status_code == 201
    assert refused(answers[1]) == (409, "entry_limit_reached", [])
    assert counts(salon.target, salon.id)["employees"] == 50


@pytest.mark.parametrize(("method", "status"), [("PUT", 200), ("DELETE", 204)])
async def test_a_change_to_one_entry_waits_for_the_write_before_it(
    salon: Salon, monkeypatch: pytest.MonkeyPatch, method: str, status: int
) -> None:
    """The first write is of another table, so only the business's lock can hold it."""
    made = (await salon.call("POST", "/brain/services", {"name": "a"}, ok=201)).json()
    body = {"name": "b"} if method == "PUT" else None
    answers = await race(
        salon,
        monkeypatch,
        ("POST", "/brain/employees", {"name": "a"}),
        (method, f"/brain/services/{made['id']}", body),
    )
    assert [a.status_code for a in answers] == [201, status]
    names = [s["name"] for s in (await salon.brain())["services"]]
    assert names == (["b"] if method == "PUT" else [])


async def test_a_held_write_lock_is_a_503_for_the_owner_and_nothing_to_a_stranger(
    salon: Salon,
    sessions: SessionFactory,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_auth_context, "USER_STATEMENT_TIMEOUT", "300ms")
    call = ("POST", "/brain/employees", {"name": "a"})
    async with scope(sessions, salon.user.id) as session:
        await brain_service.take_write_lock(session, salon.id)
        assert refused(await salon.call(*call)) == (503, "database_unavailable", [])
        # The role is checked before the lock, so a stranger never waits for it (and
        # never holds it).
        owner, salon.user = salon.user, auth_users[1]
        assert refused(await salon.call(*call)) == (404, "not_found", [])
        salon.user = owner
    await salon.call(*call, ok=201)
    assert counts(salon.target, salon.id)["employees"] == 1  # the 503 wrote nothing


# --- refusals -------------------------------------------------------------------------


async def test_a_taken_key_is_a_409_that_names_the_field(salon: Salon) -> None:
    cases: list[tuple[str, Json, Json, str]] = [
        ("services", {"name": "Cut"}, {"name": "Other"}, "name"),
        (
            "hours",
            {"on_date": "2027-04-22", "is_closed": True},
            {"on_date": "2027-04-23", "is_closed": True},
            "on_date",
        ),
        (
            "hours",
            {"weekday": 1, "is_closed": True},
            {"weekday": 2, "is_closed": True},
            "weekday",
        ),
    ]
    for path, taken, other, field in cases:
        url = f"/brain/{path}"
        await salon.call("POST", url, taken, ok=201)
        free = (await salon.call("POST", url, other, ok=201)).json()
        before = (counts(salon.target, salon.id), salon.events())
        expected = (409, "duplicate_entry", [(["body", field], "duplicate_entry")])
        assert refused(await salon.call("POST", url, taken)) == expected
        renamed = await salon.call("PUT", f"{url}/{free['id']}", taken)
        assert refused(renamed) == expected
        assert (counts(salon.target, salon.id), salon.events()) == before


async def test_a_full_list_refuses_one_more_and_still_allows_an_edit(
    salon: Salon,
) -> None:
    full = {
        "services": ("services", "name", "'s' || g", 200),
        "employees": ("employees", "name", "'e' || g", 50),
        "faqs": ("faqs", "question, answer", "'q' || g, 'a'", 100),
        "hours": (
            "business_hours",
            "on_date, is_closed",
            "date '2030-01-01' + g, true",
            100,
        ),
    }
    for path, rows in full.items():
        salon.add_rows(*rows)
        _, small, fuller, _ = LISTS[path]
        answer = await salon.call("POST", f"/brain/{path}", small)
        assert refused(answer) == (409, "entry_limit_reached", []), path
        assert counts(salon.target, salon.id)[rows[0]] == rows[3]
        entry = (await salon.brain())[path][0]["id"]
        await salon.call("PUT", f"/brain/{path}/{entry}", fuller, ok=200)
    assert len(salon.events()) == len(full)


async def test_weekly_and_dated_days_fill_one_list_and_a_full_one_can_change_a_day(
    salon: Salon,
) -> None:
    salon.add_rows(
        "business_hours", "on_date, is_closed", "date '2030-01-01' + g, true", 99
    )
    week = "/brain/weekly-hours"
    await salon.call("PUT", week, {"days": [day(1)]}, ok=200)
    full: Any = (409, "entry_limit_reached", [])
    dated = {"on_date": "2027-04-22", "is_closed": True}
    assert refused(await salon.call("POST", "/brain/hours", dated)) == full
    # One day for another: the old one goes first, so there is a place.
    await salon.call("PUT", week, {"days": [day(0)]}, ok=200)
    before = (salon.rows("business_hours"), salon.events())
    # One more is too many, and the day that was free to change did not change either.
    assert refused(await salon.call("PUT", week, {"days": [day(2), day(3)]})) == full
    assert (salon.rows("business_hours"), salon.events()) == before
    assert len(before[0]) == 100


async def test_a_body_may_not_name_what_the_server_makes(salon: Salon) -> None:
    for path, (_, small, _, _) in LISTS.items():
        for field in ("id", "business_id", "source"):
            body = {**small, field: str(uuid.uuid4())}
            answer = await salon.call("POST", f"/brain/{path}", body)
            assert refused(answer) == (
                422,
                "validation_error",
                [(["body", field], "extra_forbidden")],
            )
    answer = await salon.call("PUT", "/brain/location", {"city": "a", "source": "x"})
    assert refused(answer)[2] == [(["body", "source"], "extra_forbidden")]
    assert set(counts(salon.target, salon.id).values()) == {0}


async def test_a_bad_field_and_a_bad_pair_are_named_differently(salon: Salon) -> None:
    """A field's own error has its name; a cross-field rule (the price pair, a day's
    times) has only `body`."""
    bad_name = await salon.call("POST", "/brain/services", {"name": " "})
    assert refused(bad_name)[2] == [(["body", "name"], "value_error")]
    for path, body in (
        ("services", {"name": "a", "price_kind": "fixed"}),
        ("hours", {"on_date": "2027-04-22", "opens_at": "09:00"}),
    ):
        answer = await salon.call("POST", f"/brain/{path}", body)
        assert refused(answer) == (422, "validation_error", [(["body"], "value_error")])


# --- roles ----------------------------------------------------------------------------

ENTRY = uuid.UUID(int=0)
EDITS: list[tuple[str, str, Json | None]] = [
    ("PUT", "/brain/location", {"city": "a"}),
    ("PUT", "/brain/preferences", {}),
    ("PUT", "/brain/weekly-hours", {"days": []}),
    ("PUT", "/brain/policies", {"policies": []}),
    *(("POST", f"/brain/{path}", small) for path, (_, small, _, _) in LISTS.items()),
    *(
        ("PUT", f"/brain/{path}/{ENTRY}", small)
        for path, (_, small, _, _) in LISTS.items()
    ),
    *(("DELETE", f"/brain/{path}/{ENTRY}", None) for path in LISTS),
]
PUBLISH: tuple[str, str, Json | None] = (
    "POST",
    "/snapshots",
    {"approved_hash": NOT_THE_DRAFT},
)
READS: list[tuple[str, str, Json | None]] = [
    ("GET", "/brain", None),
    ("GET", "/snapshots/live", None),
    ("GET", "/snapshots", None),
]


@pytest.mark.parametrize("role", ["administrator", "operator", "viewer"])
async def test_an_administrator_edits_the_others_only_read_and_only_the_owner_publishes(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers, role: str
) -> None:
    salon = Salon(http, throwaway, auth_users[0], role)
    fill(throwaway, salon.id)
    for call in READS:
        await salon.call(*call, ok=200)
    before = (counts(throwaway, salon.id), state(throwaway, salon.id))
    assert refused(await salon.call(*PUBLISH)) == (403, "forbidden", [])
    if role == "administrator":
        for method, path, body in EDITS:
            # Allowed: the entry named is nowhere, so an edit of it is "not found".
            made = 201 if method == "POST" else 200
            expected = 404 if str(ENTRY) in path else made
            await salon.call(method, path, body, ok=expected)
        return
    for call in EDITS:
        assert refused(await salon.call(*call)) == (403, "forbidden", []), call
    assert (counts(throwaway, salon.id), state(throwaway, salon.id)) == before
    assert salon.events() == []


async def test_signed_out_is_401_everywhere(salon: Salon) -> None:
    for method, path, body in [*READS, *EDITS, PUBLISH]:
        answer = await salon.http.request(
            method, f"/v1/businesses/{salon.id}{path}", json=body
        )
        assert refused(answer) == (401, "unauthenticated", []), (method, path)


NEW_SERVICE = {"name": "חדש", "price_kind": "on_consultation"}

# --- publish --------------------------------------------------------------------------


async def test_publish_makes_a_version_only_when_something_changed(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    live = await salon.call("GET", "/snapshots/live", ok=200)
    assert live.json() == {"live": None}
    seen = []
    for edit in (False, False, True):
        if edit:
            await salon.call("POST", "/brain/services", NEW_SERVICE, ok=201)
        result = (
            await publish_over_http(salon.call, simulated=salon.simulate, ok=200)
        ).json()
        seen.append((result["created"], result["snapshot"]["version"]))
        now = (await salon.call("GET", "/snapshots/live", ok=200)).json()
        assert now == {"live": result["snapshot"]}
        assert now["live"]["is_live"] and "document" not in now["live"]
    assert seen == [(True, 1), (False, 1), (True, 2)]


async def test_the_version_list_is_newest_first_with_the_live_one_and_nothing_else(
    salon: Salon,
) -> None:
    """The playground's picker (T105): version, live, published_at; no document, hash or
    user. Before the first publish it is empty."""
    assert (await salon.call("GET", "/snapshots", ok=200)).json() == {
        "versions": [],
        "truncated": False,
    }
    fill(salon.target, salon.id)
    await publish_over_http(salon.call, simulated=salon.simulate, ok=200)
    await salon.call("POST", "/brain/services", NEW_SERVICE, ok=201)
    await publish_over_http(salon.call, simulated=salon.simulate, ok=200)
    audited = salon.events()
    listed = await salon.call("GET", "/snapshots", ok=200)
    body = listed.json()
    assert [(v["version"], v["is_live"]) for v in body["versions"]] == [
        (2, True),
        (1, False),
    ]
    assert body["truncated"] is False
    assert all(
        set(v) == {"version", "is_live", "published_at"} for v in body["versions"]
    )
    assert salon.events() == audited  # reading writes nothing
    for word in ("document", "content_hash", "published_by", 'id"'):
        assert word not in listed.text


async def test_a_refused_publish_gives_every_failed_gate_and_writes_nothing(
    salon: Salon,
) -> None:
    def gates(answer: httpx.Response) -> dict[str, list[Any]]:
        status, code, details = refused(answer)
        assert (status, code) == (409, "publish_refused")
        return {kind: loc for loc, kind in details}

    view = (await salon.call("GET", "/snapshots/publish", ok=200)).json()
    nothing = await salon.call(
        "POST", "/snapshots", {"approved_hash": view["draft_hash"]}
    )
    found = gates(nothing)
    assert found["document"] == ["document", "no_services", "no_weekly_hours"]
    # The handoff gate passes on T301's default rules, an empty Brain included. An empty
    # Brain cannot be simulated, so the simulation gate fails with the rest.
    assert set(found) == {"document", "critical_facts", "simulation"}
    assert found["simulation"] == ["simulation", "simulation_missing"]
    fill(salon.target, salon.id)
    salon.add_rows("services", "name, description", "'S' || g, repeat('x', 1000)", 70)
    view = (await salon.call("GET", "/snapshots/publish", ok=200)).json()
    too_long = await publish_over_http(salon.call)
    assert gates(too_long)["document"] == ["document", "document_too_large"]
    assert state(salon.target, salon.id) == ([], [], 0)


# --- one person, two businesses -------------------------------------------------------


async def test_the_owner_of_two_businesses_changes_only_the_one_in_the_path(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers
) -> None:
    """Row-Level Security lets this user see both, so only the services' own
    `business_id` filter keeps a write and a cap inside the business named."""
    a = Salon(http, throwaway, auth_users[0], "owner")
    b = Salon(http, throwaway, auth_users[0], "owner")
    fill(throwaway, b.id)
    b.add_rows("employees", "name", "'עובדת ' || g", 50)
    tables = list(counts(throwaway, b.id))
    before = [b.rows(table) for table in tables]
    theirs = (await b.brain())["employees"][0]["id"]
    for method, body in (("PUT", {"name": "a"}), ("DELETE", None)):
        answer = await a.call(method, f"/brain/employees/{theirs}", body)
        assert refused(answer) == (404, "not_found", [])
    await a.call("PUT", "/brain/location", {"city": "a"}, ok=200)
    await a.call("POST", "/brain/employees", {"name": "a"}, ok=201)
    assert [b.rows(table) for table in tables] == before
    assert b.events() == []


@pytest.mark.parametrize("name", SETS)
async def test_a_set_never_reads_or_touches_the_same_keys_of_the_other_business(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers, name: str
) -> None:
    path, body, table, _, first, second, _ = SETS[name]
    url = f"/brain/{path}"
    a = Salon(http, throwaway, auth_users[0], "owner")
    b = Salon(http, throwaway, auth_users[0], "owner")
    for salon in (a, b):
        await salon.call("PUT", url, {body: first}, ok=200)
    # Both ways round, so it does not matter whose rows the database returns last.
    for one, other, wanted in ((a, b, second), (b, a, second), (a, b, [])):
        before = (other.rows(table), other.events())
        saved = (await one.call("PUT", url, {body: wanted}, ok=200)).json()[body]
        assert [{k: s[k] for k in w} for s, w in zip(saved, wanted, strict=True)] == (
            wanted
        )
        assert list(stored(await one.brain(), name).values()) == saved
        assert (other.rows(table), other.events()) == before
