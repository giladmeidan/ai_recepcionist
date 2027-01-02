"""Publishing through the gates (T307): the view, the hash, the refusals, the restore,
over HTTP as the owner (and the other roles) reach them, on a throwaway database.

Each gate is made to fail on its own by what the test writes as `postgres`; the pure
checks are `apps/api/tests/test_publish_gates.py`. A refusal here always ends with the
same assertion: no snapshot, no pointer move, no audit row (`state`)."""

import copy
import json
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from aibos_api.modules.brain.models import EntryKind
from aibos_api.modules.proposals.entries import match_key

from tests.integration.test_brain import events
from tests.integration.test_brain_routes import (
    NEW_SERVICE,
    Json,
    Salon,
    http,
    refused,
    salon,
)
from tests.integration.test_businesses import AuthUsers, Target, bearer, throwaway
from tests.integration.test_snapshots import CUT, fill, set_price, state
from tests.support.diary_mode import set_mode
from tests.support.publishable import (
    NOT_THE_DRAFT,
    handoff_off_sql,
    handoff_on_sql,
    publish_over_http,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t307_"
VIEW = "/snapshots/publish"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t307_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


async def view(salon: Salon) -> Json:
    body: Json = (await salon.call("GET", VIEW, ok=200)).json()
    return body


def gates_of(shown: Json) -> dict[str, Json]:
    return {g["id"]: g for g in shown["gates"]}


async def publish_hash(
    salon: Salon, approved: str, *, ok: int | None = None, simulate: bool = True
) -> Any:
    """What the owner does with the hash: after a passing run of the draft (a test of
    the simulation gate itself passes `simulate=False` and makes its own)."""
    if simulate:
        await salon.simulate()
    return await salon.call("POST", "/snapshots", {"approved_hash": approved}, ok=ok)


def suggest(
    salon: Salon, kind: str, key: str | None, fields: Json, source: str = "website"
) -> None:
    """An open suggestion, as `postgres` (no route makes one)."""
    salon.target.sql(
        "insert into public.proposals (business_id, kind, source, suggested, "
        f"match_key, quote) values ('{salon.id}', '{kind}', '{source}', "
        f"'{json.dumps(fields, ensure_ascii=False)}', "
        f"'{key or match_key(EntryKind(kind), fields)}', 'q')"
    )


def only_failing(shown: Json) -> dict[str, list[str]]:
    """The gates that fail, the simulation's left out: these tests are about the other
    gates, and the simulation's has its own (`test_simulation_gate.py`)."""
    return {
        g["id"]: g["items"]
        for g in shown["gates"]
        if not g["passed"] and g["id"] != "simulation"
    }


# --- the view and each gate ---------------------------------------------------------


async def test_before_the_first_publish_the_view_has_a_hash_no_changes_and_no_history(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    shown = await view(salon)
    assert (shown["next_version"], shown["live"], shown["unchanged"]) == (
        1,
        None,
        False,
    )
    assert shown["changes"] is None and shown["history"] == []
    assert len(shown["draft_hash"]) == 64
    assert [g["id"] for g in shown["gates"]] == [
        "document",
        "critical_facts",
        "critical_conflicts",
        "handoff",
        "calendar",
        "whatsapp",
        "simulation",
    ]
    assert only_failing(shown) == {}
    assert state(salon.target, salon.id) == ([], [], 0)  # reading wrote nothing


async def test_a_critical_fact_missing_or_only_waiting_fails_the_facts_gate(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    salon.target.sql(
        f"delete from public.business_hours where business_id = '{salon.id}' "
        "and weekday = 2"
    )
    assert only_failing(await view(salon)) == {"critical_facts": ["hours.tuesday"]}
    # A suggestion that would answer it is not an answer.
    suggest(salon, "hours", "2", {"weekday": 2, "is_closed": True})
    assert only_failing(await view(salon)) == {"critical_facts": ["hours.tuesday"]}


async def test_a_critical_fact_said_to_be_none_passes_and_is_listed_apart(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    salon.target.sql(
        f"update public.business_locations set phone = null "
        f"where business_id = '{salon.id}'"
    )
    assert only_failing(await view(salon)) == {"critical_facts": ["location.phone"]}
    salon.target.sql(
        "insert into public.brain_nones (business_id, kind, field, quote) "
        f"values ('{salon.id}', 'location', 'phone', 'אין טלפון')"
    )
    shown = await view(salon)
    assert only_failing(shown) == {}
    assert gates_of(shown)["critical_facts"]["apart"] == ["location.phone"]


async def test_each_conflict_about_a_critical_fact_blocks_and_the_others_do_not(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    # A price on the website that replaces the known one.
    suggest(
        salon,
        "service",
        None,
        {"name": CUT, "price_kind": "fixed", "price_amount": "250.00"},
    )
    assert only_failing(await view(salon)) == {
        "critical_conflicts": ["services.prices"]
    }
    # Two suggestions with different Sunday hours.
    suggest(
        salon, "hours", "0", {"weekday": 0, "opens_at": "08:00", "closes_at": "12:00"}
    )
    suggest(
        salon, "hours", "0", {"weekday": 0, "opens_at": "09:30", "closes_at": "12:00"}
    )
    # A cancellation policy that two sources disagree on.
    for text in ("24 שעות", "48 שעות"):
        suggest(
            salon,
            "policy",
            "cancellation",
            {"topic": "cancellation", "statement": text},
        )
    assert only_failing(await view(salon)) == {
        "critical_conflicts": [
            "hours.sunday",
            "services.prices",
            "policies.cancellation",
        ]
    }


async def test_a_conflict_about_the_email_or_a_service_description_does_not_block(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    salon.target.sql(
        f"update public.business_locations set email = 'a@example.com' "
        f"where business_id = '{salon.id}'"
    )
    suggest(
        salon, "location", "location", {"city": "תל אביב", "email": "b@example.com"}
    )
    suggest(salon, "service", None, {"name": CUT, "description": "חדש"})
    assert only_failing(await view(salon)) == {}


async def test_the_handoff_gate_needs_handing_over_on_and_a_when_to_do_it(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)  # the words are there, and no configuration: defaults
    assert only_failing(await view(salon)) == {}
    # Handing over switched off blocks, though the words say when she hands over.
    salon.target.sql(handoff_off_sql(salon.id))
    assert only_failing(await view(salon)) == {"handoff": ["handoff_off"]}
    # On again with only rules that take a message and no words: no when.
    salon.target.sql(handoff_on_sql(salon.id))
    salon.target.sql(
        "update public.receptionist_configuration set handoff_rules = "
        """'[{"condition":"complaint","action":"take_message"}]'::jsonb """
        f"where business_id = '{salon.id}'; "
        "update public.preferences set handoff_rules = null "
        f"where business_id = '{salon.id}'"
    )
    assert only_failing(await view(salon)) == {"handoff": ["no_handoff_rule"]}
    # A none said for the words is not a when, and is not listed apart on the facts.
    salon.target.sql(
        "insert into public.brain_nones (business_id, kind, field, quote) "
        f"values ('{salon.id}', 'preferences', 'handoff_rules', 'אין')"
    )
    shown = await view(salon)
    assert only_failing(shown) == {"handoff": ["no_handoff_rule"]}
    assert gates_of(shown)["critical_facts"]["apart"] == []
    # The owner's words are a when.
    salon.target.sql(
        "update public.preferences set handoff_rules = 'מעבירים לבעלת העסק' "
        f"where business_id = '{salon.id}'"
    )
    assert only_failing(await view(salon)) == {}


def booking_sql(business: uuid.UUID, on: bool) -> str:
    return (
        "insert into public.receptionist_configuration (business_id, book) "
        f"values ('{business}', {str(on).lower()}) on conflict (business_id) do update "
        f"set book = {str(on).lower()}"
    )


def google_sql(salon: Salon, status: str) -> str:
    """The business's Google Calendar connection, as `postgres` (T303): no secret is
    needed for the gate, which reads the status only."""
    return (
        "insert into public.integrations (business_id, provider, status, scopes, "
        f"connected_by) values ('{salon.id}', 'google_calendar', '{status}', "
        f"'{{openid}}', '{salon.user.id}') on conflict (business_id, provider) do "
        f"update set status = '{status}'"
    )


async def test_the_calendar_gate_stops_booking_on_a_calendar_that_needs_reconnect(
    salon: Salon,
) -> None:
    """T303 criterion 13: booking on and the Google connection needs reconnecting fails
    with its reason; booking off, no connection or a healthy one passes; a rollback is
    never gated."""
    fill(salon.target, salon.id)
    salon.target.sql(booking_sql(salon.id, True))
    assert only_failing(await view(salon)) == {}  # no connection: she takes a message
    salon.target.sql(google_sql(salon, "connected"))
    shown = await view(salon)
    assert only_failing(shown) == {}
    # Version 1: booking on, the calendar connected.
    first = (await publish_hash(salon, shown["draft_hash"], ok=200)).json()
    assert first["snapshot"]["version"] == 1
    salon.target.sql(google_sql(salon, "needs_reconnect"))
    shown = await view(salon)
    assert only_failing(shown) == {"calendar": ["calendar_needs_reconnect"]}
    answer = await publish_hash(salon, shown["draft_hash"], ok=409)
    assert refused(answer) == (
        409,
        "publish_refused",
        [(["calendar", "calendar_needs_reconnect"], "calendar")],
    )
    # Version 2: booking off passes.
    salon.target.sql(booking_sql(salon.id, False))
    shown = await view(salon)
    assert only_failing(shown) == {}
    second = (await publish_hash(salon, shown["draft_hash"], ok=200)).json()
    assert second["snapshot"]["version"] == 2
    salon.target.sql(booking_sql(salon.id, True))
    shown = await view(salon)
    assert only_failing(shown) == {"calendar": ["calendar_needs_reconnect"]}
    await publish_hash(salon, shown["draft_hash"], ok=409)
    # A rollback is never gated (review M4): version 1 books and the calendar still
    # needs reconnecting, yet it is live again.
    restored = (
        await salon.call("POST", "/snapshots/rollback", {"version": 1}, ok=200)
    ).json()
    assert restored["changed"] is True and restored["snapshot"]["version"] == 1
    assert (await view(salon))["live"]["version"] == 1


@pytest.mark.parametrize("paused", ["null", "now()"], ids=["own", "paused"])
async def test_a_salon_on_our_diary_is_not_stopped_by_an_expired_google(
    salon: Salon, paused: str
) -> None:
    """T354: nothing she books goes to Google then. Only its own mode counts, and back
    on Google the gate is as it was."""
    fill(salon.target, salon.id)
    salon.target.sql(booking_sql(salon.id, True))
    salon.target.sql(google_sql(salon, "needs_reconnect"))
    stopped = {"calendar": ["calendar_needs_reconnect"]}
    (other,) = salon.target.sql(
        "insert into public.businesses (name, time_zone, category, created_by) values "
        f"('אחר', 'UTC', 'other', '{salon.user.id}') returning id"
    )
    set_mode(salon.target.sql, other, "own")
    assert only_failing(await view(salon)) == stopped
    set_mode(salon.target.sql, salon.id, "own")
    salon.target.sql(
        f"update public.diary_settings set paused_at = {paused} "
        f"where business_id = '{salon.id}'"
    )
    shown = await view(salon)
    assert only_failing(shown) == {}
    set_mode(salon.target.sql, salon.id, "google")
    assert only_failing(await view(salon)) == stopped
    answer = await publish_hash(salon, shown["draft_hash"], ok=409)
    assert refused(answer)[1] == "publish_refused"
    set_mode(salon.target.sql, salon.id, "own")
    made = (await publish_hash(salon, shown["draft_hash"], ok=200)).json()
    assert made["snapshot"]["version"] == 1


def whatsapp_sql(
    salon: Salon, account: str, code: str | None, status: str = "active"
) -> str:
    """The business's WhatsApp connection, as `postgres` (T318): no secret is needed for
    the gate, which reads the last check's code only."""
    checked = "null, null" if code is None else f"now(), '{code}'"
    return (
        "insert into public.channel_connections (business_id, channel, provider, "
        "provider_account_id, status, last_checked_at, last_check_code) values "
        f"('{salon.id}', 'whatsapp', 'whatsapp_cloud', '{account}', '{status}', "
        f"{checked})"
    )


async def test_the_whatsapp_gate_fails_only_for_the_real_number_that_needs_a_reconnect(
    salon: Salon,
) -> None:
    """T318 criterion 6: no number, only the simulator's, a never-checked, a healthy
    or a disconnected real one pass; a real one whose last check says reconnect fails
    with its reason (each such code), the publish is refused, a rollback passes."""
    fill(salon.target, salon.id)
    sim = f"sim.{salon.id}"
    # Only the simulator's connection, even with a check that says reconnect: not hers.
    salon.target.sql(whatsapp_sql(salon, sim, "token_refused"))
    shown = await view(salon)
    assert only_failing(shown) == {}
    first = (await publish_hash(salon, shown["draft_hash"], ok=200)).json()
    assert first["snapshot"]["version"] == 1
    real = "104000000000077"
    salon.target.sql(whatsapp_sql(salon, real, None))
    assert only_failing(await view(salon)) == {}  # never checked
    for code, failing in (
        ("ok", False),
        ("token_refused", True),
        ("number_not_found", True),
        ("unreadable", True),
    ):
        salon.target.sql(
            "update public.channel_connections set last_checked_at = now(), "
            f"last_check_code = '{code}' where provider_account_id = '{real}'"
        )
        shown = await view(salon)
        want = {"whatsapp": ["whatsapp_needs_reconnect"]} if failing else {}
        assert only_failing(shown) == want, code
    answer = await publish_hash(salon, shown["draft_hash"], ok=409)
    assert refused(answer) == (
        409,
        "publish_refused",
        [(["whatsapp", "whatsapp_needs_reconnect"], "whatsapp")],
    )
    # A disconnected number is not a connection: it passes.
    salon.target.sql(
        "update public.channel_connections set status = 'disabled' "
        f"where provider_account_id = '{real}'"
    )
    shown = await view(salon)
    assert only_failing(shown) == {}
    # Version 2 while the number is disconnected; then it needs a reconnect again, and
    # a rollback to version 1 is never gated.
    set_price(salon.target, salon.id, "99")
    shown = await view(salon)
    second = (await publish_hash(salon, shown["draft_hash"], ok=200)).json()
    assert second["snapshot"]["version"] == 2
    salon.target.sql(
        "update public.channel_connections set status = 'active' "
        f"where provider_account_id = '{real}'"
    )
    assert only_failing(await view(salon)) == {"whatsapp": ["whatsapp_needs_reconnect"]}
    restored = (
        await salon.call("POST", "/snapshots/rollback", {"version": 1}, ok=200)
    ).json()
    assert restored["changed"] is True
    assert restored["snapshot"]["version"] == 1


# --- publishing what was shown ------------------------------------------------------


async def test_publishing_the_hash_shown_makes_a_version_and_the_same_hash_makes_none(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    shown = await view(salon)
    first = (await publish_hash(salon, shown["draft_hash"], ok=200)).json()
    assert (first["created"], first["snapshot"]["version"]) == (True, 1)
    rows, pointer, audit = state(salon.target, salon.id)
    assert (len(rows), pointer, audit) == (1, [first["snapshot"]["id"]], 1)
    again = (await publish_hash(salon, shown["draft_hash"], ok=200)).json()
    assert (again["created"], again["snapshot"]["version"]) == (False, 1)
    assert state(salon.target, salon.id) == (rows, pointer, audit)
    (event,) = [e for e in salon.events() if e[0] == "snapshot.published"]
    assert event[1]["version"] == 1
    after = await view(salon)
    assert after["unchanged"] and after["live"]["version"] == 1
    assert (after["next_version"], after["changes"]) == (2, {"rows": []})


async def test_every_refusal_writes_nothing(salon: Salon) -> None:
    fill(salon.target, salon.id)
    shown = await view(salon)
    empty = state(salon.target, salon.id)

    # Another hash than the draft's.
    other = await publish_hash(salon, NOT_THE_DRAFT)
    assert refused(other) == (409, "publish_refused", [([], "draft_changed")])
    # An edit after the view: the hash the owner approved is not the draft's.
    set_price(salon.target, salon.id, "190")
    stale = await publish_hash(salon, shown["draft_hash"])
    assert refused(stale) == (409, "publish_refused", [([], "draft_changed")])
    # A gate that fails at publish time, though the view passed: the suggestion arrived
    # after it (it does not change the draft, so the hash is still the draft's).
    shown = await view(salon)
    assert only_failing(shown) == {}
    suggest(
        salon, "service", None, {"name": CUT, "price_kind": "from", "price_amount": "9"}
    )
    blocked = await publish_hash(salon, shown["draft_hash"])
    assert refused(blocked) == (
        409,
        "publish_refused",
        [(["critical_conflicts", "services.prices"], "critical_conflicts")],
    )
    # A missing or malformed hash is a validation error, not a refusal.
    for body in ({}, {"approved_hash": "abc"}, {"approved_hash": "A" * 64}, None):
        answer = await salon.call("POST", "/snapshots", body)
        assert answer.status_code == 422, body
    assert state(salon.target, salon.id) == empty


# --- who may do what ----------------------------------------------------------------


async def test_every_role_but_the_owner_reads_the_view_not_publish_or_restore(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers
) -> None:
    for role in ("administrator", "operator", "viewer"):
        member = Salon(http, throwaway, auth_users[0], role)
        fill(throwaway, member.id)
        shown = await view(member)
        before = state(throwaway, member.id)
        for method, path, body in (
            ("POST", "/snapshots", {"approved_hash": shown["draft_hash"]}),
            ("POST", "/snapshots/rollback", {"version": 1}),
        ):
            answer = await member.call(method, path, body)
            assert refused(answer) == (403, "forbidden", []), (role, path)
        assert state(throwaway, member.id) == before == ([], [], 0)


async def test_a_stranger_gets_not_found_on_the_three_routes_as_for_a_missing_business(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers
) -> None:
    mine = Salon(http, throwaway, auth_users[0], "owner")
    fill(throwaway, mine.id)
    shown = await view(mine)
    theirs = Salon(http, throwaway, auth_users[1], "owner")

    async def answers(business: uuid.UUID) -> list[tuple[int, str, str]]:
        found = []
        for method, path, body in (
            ("GET", VIEW, None),
            ("POST", "/snapshots", {"approved_hash": shown["draft_hash"]}),
            ("POST", "/snapshots/rollback", {"version": 1}),
        ):
            response = await http.request(
                method,
                f"/v1/businesses/{business}{path}",
                json=body,
                headers=bearer(theirs.user),
            )
            error = response.json()["error"]
            found.append((response.status_code, error["code"], error["message"]))
        return found

    assert await answers(mine.id) == await answers(uuid.uuid4())
    assert {a[:2] for a in await answers(mine.id)} == {(404, "not_found")}
    assert state(throwaway, mine.id) == ([], [], 0)


async def test_a_restore_of_an_unknown_version_is_not_found_and_writes_nothing(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    await publish_over_http(salon.call, simulated=salon.simulate, ok=200)
    before = state(salon.target, salon.id)
    for version in (2, 99):
        answer = await salon.call("POST", "/snapshots/rollback", {"version": version})
        assert refused(answer) == (404, "not_found", [])
    for body in ({}, {"version": 0}, {"version": "x"}):
        assert (
            await salon.call("POST", "/snapshots/rollback", body)
        ).status_code == 422
    assert state(salon.target, salon.id) == before


async def test_a_conflict_that_is_rejected_stops_blocking_the_publish(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    suggest(
        salon,
        "service",
        None,
        {"name": CUT, "price_kind": "fixed", "price_amount": "250.00"},
    )
    shown = await view(salon)
    assert only_failing(shown) == {"critical_conflicts": ["services.prices"]}
    refusal = await publish_hash(salon, shown["draft_hash"])
    assert refused(refusal)[1] == "publish_refused"
    (waiting,) = salon.target.sql(
        f"select id from public.proposals where business_id = '{salon.id}'"
    )
    await salon.call("POST", f"/proposals/{waiting}/reject", ok=204)
    cleared = await view(salon)
    assert only_failing(cleared) == {}
    made = (await publish_hash(salon, cleared["draft_hash"], ok=200)).json()
    assert made["created"] is True


async def test_the_bounds_of_the_hash_and_the_version_and_the_role_before_the_hash(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers
) -> None:
    owner = Salon(http, throwaway, auth_users[0], "owner")
    fill(throwaway, owner.id)
    for approved in ("a" * 63, "a" * 65, "a" * 63 + "G"):
        answer = await owner.call("POST", "/snapshots", {"approved_hash": approved})
        assert answer.status_code == 422, approved
    for version in (0, -1, 2_147_483_648):
        answer = await owner.call("POST", "/snapshots/rollback", {"version": version})
        assert answer.status_code == 422, version
    # The biggest the column holds is a version that is not there, not an error.
    answer = await owner.call("POST", "/snapshots/rollback", {"version": 2_147_483_647})
    assert refused(answer) == (404, "not_found", [])
    # A member who may not publish is told so before the hash is looked at.
    admin = Salon(http, throwaway, auth_users[0], "administrator")
    fill(throwaway, admin.id)
    answer = await admin.call("POST", "/snapshots", {"approved_hash": NOT_THE_DRAFT})
    assert refused(answer) == (403, "forbidden", [])
    assert state(throwaway, owner.id) == state(throwaway, admin.id) == ([], [], 0)


async def test_a_history_longer_than_the_list_says_it_is_cut_and_keeps_the_live_one(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    first = (
        await publish_over_http(salon.call, simulated=salon.simulate, ok=200)
    ).json()
    salon.target.sql(
        "insert into public.snapshots (business_id, version, schema_version, document, "
        "content_hash, size_chars, published_by) "
        "select business_id, v, schema_version, document, content_hash, size_chars, "
        "published_by from public.snapshots, generate_series(2, 55) v "
        f"where business_id = '{salon.id}' and version = 1"
    )
    shown = await view(salon)
    assert shown["history_truncated"] is True
    versions = [h["version"] for h in shown["history"]]
    # The 50 newest, and the live one (version 1) though it is older.
    assert versions == [*range(55, 5, -1), 1]
    assert shown["live"]["version"] == 1 and first["snapshot"]["version"] == 1
    assert shown["next_version"] == 56


# --- what changes -------------------------------------------------------------------


def row(
    shown: Json, section: str, item: str | None, name: str
) -> tuple[str, str | None, str | None]:
    (found,) = [
        r
        for r in shown["changes"]["rows"]
        if (r["section"], r["item"], r["field"]) == (section, item, name)
    ]
    return found["kind"], found["before"], found["after"]


async def test_the_changes_show_what_the_owner_edited_with_before_and_after(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    salon.target.sql(
        f"insert into public.faqs (business_id, question, answer) "
        f"values ('{salon.id}', 'יש חניה?', 'כן')"
    )
    await publish_over_http(salon.call, simulated=salon.simulate, ok=200)
    unchanged = await view(salon)
    assert unchanged["unchanged"] and unchanged["changes"] == {"rows": []}
    salon.target.sql(
        f"update public.business_hours set closes_at = '14:00' "
        f"where business_id = '{salon.id}' and weekday = 4; "
        f"update public.preferences set reply_length = 'detailed' "
        f"where business_id = '{salon.id}'; "
        f"delete from public.faqs where business_id = '{salon.id}'; "
        f"insert into public.services (business_id, name, price_kind, price_amount, "
        f"duration_minutes) values ('{salon.id}', 'החלקה', 'fixed', 400, 120)"
    )
    shown = await view(salon)
    assert not shown["unchanged"] and shown["next_version"] == 2
    assert row(shown, "hours.weekly", "thursday", "closes_at") == (
        "changed",
        "17:00",
        "14:00",
    )
    assert row(shown, "services", "החלקה", "price.amount") == ("added", None, "400.00")
    assert row(shown, "services", "החלקה", "duration_minutes") == ("added", None, "120")
    assert row(shown, "faqs", "יש חניה?", "answer") == ("removed", "כן", None)
    assert row(shown, "preferences", None, "reply_length") == (
        "changed",
        None,
        "detailed",
    )
    assert only_failing(shown) == {}  # a new priced service passes


# --- history and the restore --------------------------------------------------------


async def test_the_history_lists_who_published_and_a_restore_moves_the_pointer_only(
    salon: Salon, auth_users: AuthUsers
) -> None:
    fill(salon.target, salon.id)
    await publish_over_http(salon.call, simulated=salon.simulate, ok=200)
    set_price(salon.target, salon.id, "190")
    await publish_over_http(salon.call, simulated=salon.simulate, ok=200)
    # A second owner publishes version 3.
    salon.target.sql(
        "insert into public.business_members (business_id, user_id, role) "
        f"values ('{salon.id}', '{auth_users[1].id}', 'owner')"
    )
    set_price(salon.target, salon.id, "200")
    other = copy.copy(salon)
    other.user = auth_users[1]
    await publish_over_http(other.call, simulated=other.simulate, ok=200)

    shown = await view(salon)
    assert [
        (h["version"], h["is_live"], h["published_by_you"]) for h in shown["history"]
    ] == [
        (3, True, False),
        (2, False, True),
        (1, False, True),
    ]
    assert shown["live"]["version"] == 3 and shown["live"]["published_by_you"] is False
    assert '"published_by"' not in json.dumps(shown) and str(
        auth_users[1].id
    ) not in json.dumps(shown)
    assert shown["history_truncated"] is False

    # A conversation opened on v3 (the live one now).
    third = state(salon.target, salon.id)[1][0]
    conversation = uuid.uuid4()
    salon.target.sql(
        "insert into public.conversations (id, business_id, snapshot_id, channel) "
        f"values ('{conversation}', '{salon.id}', '{third}', 'playground')"
    )

    # Restore v1 from v3. A restore is never gated: make a gate fail first.
    salon.target.sql(handoff_off_sql(salon.id))
    assert only_failing(await view(salon)) == {"handoff": ["handoff_off"]}
    snapshots_before = state(salon.target, salon.id)[0]
    restored = (
        await salon.call("POST", "/snapshots/rollback", {"version": 1}, ok=200)
    ).json()
    assert restored["changed"] and restored["snapshot"]["version"] == 1
    rows, pointer, audit = state(salon.target, salon.id)
    assert rows == snapshots_before  # no snapshot row was touched
    assert pointer == [restored["snapshot"]["id"]] and audit == 4
    last = events(salon.target, salon.id)[-1]
    assert (last[0], last[4]) == (
        "snapshot.rolled_back",
        {"from_version": 3, "to_version": 1},
    )
    # The conversation keeps its version: a restore moves the pointer only.
    assert salon.target.sql(
        f"select snapshot_id from public.conversations where id = '{conversation}'"
    ) == [third]
    assert third != restored["snapshot"]["id"]
    again = await salon.call("POST", "/snapshots/rollback", {"version": 1}, ok=200)
    assert again.json()["changed"] is False
    assert state(salon.target, salon.id)[2] == 4

    # Put handing over back on: the next publish takes version 4 (never reused).
    salon.target.sql(handoff_on_sql(salon.id))
    now = await view(salon)
    assert now["next_version"] == 4 and now["live"]["version"] == 1
    made = (await publish_hash(salon, now["draft_hash"], ok=200)).json()
    assert made["snapshot"]["version"] == 4
    # No response names another member: only whether the caller published it.
    live = (await salon.call("GET", "/snapshots/live", ok=200)).json()
    for body in (restored, made, live):
        text_of = json.dumps(body)
        assert '"published_by"' not in text_of
        assert str(auth_users[1].id) not in text_of
    assert made["snapshot"]["published_by_you"] is True
    assert restored["snapshot"]["published_by_you"] is True  # version 1: the caller's


async def test_a_new_service_with_no_price_is_the_one_thing_the_owner_must_fix(
    salon: Salon,
) -> None:
    fill(salon.target, salon.id)
    await salon.call("POST", "/brain/services", {"name": "חדש"}, ok=201)
    assert only_failing(await view(salon)) == {"critical_facts": ["services.prices"]}
    await salon.call("POST", "/brain/services", NEW_SERVICE | {"name": "עוד"}, ok=201)
    assert only_failing(await view(salon)) == {"critical_facts": ["services.prices"]}
    assert state(salon.target, salon.id) == ([], [], 0)
    assert (
        events(salon.target, salon.id) != []
    )  # the saves were audited; no publish was
