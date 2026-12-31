"""The diary the setup offers (T351 step 1: the draft with no model), over HTTP and in
the database, on the diary tests' app and clock. The model's reading is a later step:
here every hours, treatments and cancel item starts empty."""

# The imported fixtures are used by name, as pytest wants them.
# ruff: noqa: F811

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from tests.integration.test_businesses import Target
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_diary import (
    EVERY_DAY,
    AuthUsers,
    Diary,
    Json,
    code,
    deployed,  # noqa: F401
    diary,  # noqa: F401
    serve,
)

pytestmark = pytest.mark.anyio

NOTE = "עובדת בימי שני ורביעי בלבד"  # an owner's own words: never in a log
STATEMENT = "ביטול עד שלוש שעות לפני התור"
MONDAY = [{"weekday": 1, "starts_at": "09:00", "ends_at": "17:00"}]


def add_employee(diary: Diary, name: str, notes: str | None = None) -> str:
    employee = str(uuid.uuid4())
    said = "null" if notes is None else f"'{notes}'"
    diary.target.sql(
        "insert into public.employees (business_id, id, name, notes) values "
        f"('{diary.business}', '{employee}', '{name}', {said})"
    )
    return employee


def add_policy(diary: Diary) -> None:
    diary.target.sql(
        "insert into public.policies (business_id, topic, statement) values "
        f"('{diary.business}', 'cancellation', '{STATEMENT}')"
    )


def team(diary: Diary) -> tuple[str, str]:
    return add_employee(diary, "נועה", NOTE), add_employee(diary, "דנה")


def draft_rows(diary: Diary) -> list[str]:
    return diary.target.sql(
        "select state || ' ' || items::text from public.diary_drafts "
        f"where business_id = '{diary.business}'"
    )


def diary_rows(diary: Diary) -> list[str]:
    """Every row the diary holds for the business: none before a confirm."""
    tables = ("diary_settings", "diary_staff", "diary_staff_hours")
    return diary.target.sql(
        " union all ".join(
            f"select '{table}' from public.{table} "
            f"where business_id = '{diary.business}'"
            for table in (*tables, "diary_staff_services")
        )
    )


async def status(diary: Diary) -> Json:
    return await diary.ok("GET", "/draft")


async def make(diary: Diary, **body: Any) -> Json:
    return await diary.ok("POST", "/draft", body)


async def answer(diary: Diary, item: str, **value: Any) -> Json:
    return await diary.ok("PUT", f"/draft/items/{item}", value)


async def answer_all(diary: Diary, draft: Json) -> Json:
    """The owner answers every open item with the same plain values."""
    values: dict[str, Json] = {
        "hours": {"hours": MONDAY},
        "services": {"service_ids": [str(diary.cut)]},
        "cancel": {"minutes": 180},
        "length": {"minutes": 45},
    }
    for item in draft["open_items"]:
        draft = await answer(diary, item["id"], **values[item["kind"]])
    return draft


def refusal(response: httpx.Response) -> tuple[int, str, dict[str, str]]:
    """A refused confirm or switch: the open items' ids and kinds."""
    error = response.json()["error"]
    return (
        response.status_code,
        error["code"],
        {d["loc"][2]: d["type"] for d in error.get("details") or []},
    )


# --- the offer -----------------------------------------------------------------------


async def test_the_offer_is_made_to_two_or_more_people(diary: Diary) -> None:
    nothing = {"offer": False, "allowed": True, "state": None, "draft": None}
    assert await status(diary) == nothing
    add_employee(diary, "נועה")
    assert await status(diary) == nothing
    add_employee(diary, "דנה")
    assert await status(diary) == {**nothing, "offer": True}


@pytest.mark.parametrize("path", ["decline", "discard"])
async def test_after_a_no_or_a_discard_the_offer_never_returns(
    diary: Diary, path: str
) -> None:
    team(diary)
    if path == "discard":
        await make(diary)
    assert (await diary.call("POST", f"/draft/{path}")).status_code == 204
    found = await status(diary)
    state = {"decline": "declined", "discard": "discarded"}[path]
    assert (found["offer"], found["state"], found["draft"]) == (False, state, None)
    assert (await diary.call("POST", f"/draft/{path}")).status_code == 204
    # The link on the connections screen still opens one.
    assert (await make(diary))["state"] == "open"


async def test_there_is_nothing_to_discard_without_a_draft(diary: Diary) -> None:
    assert code(await diary.call("POST", "/draft/discard"))[:2] == (404, "not_found")
    assert code(await diary.call("POST", "/draft/confirm"))[:2] == (404, "not_found")
    assert code(await diary.call("PUT", "/draft/items/cancel", {"minutes": 1}))[:2] == (
        404,
        "not_found",
    )


async def test_no_offer_to_a_business_that_books_in_our_diary(diary: Diary) -> None:
    team(diary)
    await diary.own()
    assert (await status(diary))["offer"] is False


async def test_no_offer_and_no_draft_where_our_diary_is_not_allowed(
    deployed: Diary,
) -> None:
    team(deployed)
    found = await status(deployed)
    assert (found["offer"], found["allowed"]) == (False, False)
    for path in ("/draft", "/draft/confirm"):
        refused = await deployed.call("POST", path, {})
        assert code(refused)[:2] == (409, "diary_mode_refused")
    assert draft_rows(deployed) == []


# --- making and reading --------------------------------------------------------------


async def test_a_new_draft_holds_what_code_knows_and_nothing_guessed(
    diary: Diary,
) -> None:
    noa, dana = team(diary)
    add_policy(diary)
    color = str(diary.color)
    made = await diary.call(
        "POST",
        "/draft",
        {"template": "hair_salon", "lengths": [{"service_id": color, "minutes": 90}]},
    )
    assert made.status_code == 201, made.text
    draft = made.json()
    assert (draft["state"], draft["template"], draft["reading"]) == (
        "open",
        "hair_salon",
        "nothing",
    )
    people = {person["employee_id"]: person for person in draft["people"]}
    empty = {"source": None, "words": None, "to_check": True, "value": []}
    assert people[noa] == {
        "employee_id": noa,
        "name": "נועה",
        "role": None,
        "specialties": None,
        "notes": NOTE,
        "already_there": False,
        "included": True,
        "hours": {"id": f"hours:{noa}", **empty},
        "services": {"id": f"services:{noa}", **empty},
    }
    assert draft["cancel"] == {
        **empty,
        "id": "cancel",
        "value": None,
        "statement": STATEMENT,
    }
    # The treatment with a length has no item; a suggested one is not to check.
    assert draft["lengths"] == [
        {
            "id": f"length:{color}",
            "service_id": color,
            "source": "template",
            "words": None,
            "to_check": False,
            "value": 90,
        }
    ]
    assert {t["service_id"]: t["duration_minutes"] for t in draft["treatments"]} == {
        str(diary.cut): 60,
        color: None,
    }
    assert {(i["id"], i["kind"]) for i in draft["open_items"]} == {
        (f"hours:{noa}", "hours"),
        (f"hours:{dana}", "hours"),
        (f"services:{noa}", "services"),
        (f"services:{dana}", "services"),
        ("cancel", "cancel"),
    }
    assert diary_rows(diary) == []
    # An open draft is returned as it is, whatever is sent.
    again = await diary.call("POST", "/draft", {})
    assert (again.status_code, again.json()) == (200, draft)
    assert (await status(diary))["draft"] == draft


async def test_a_length_nobody_suggested_is_empty_and_to_check(diary: Diary) -> None:
    color = str(diary.color)
    draft = await make(diary)
    assert draft["cancel"] is None
    assert draft["lengths"][0]["to_check"] is True
    assert draft["open_items"] == [{"id": f"length:{color}", "kind": "length"}]
    # Only the owner's own choice leaves a treatment with no length.
    draft = await answer(diary, f"length:{color}", minutes=None)
    assert draft["lengths"][0] == {
        "id": f"length:{color}",
        "service_id": color,
        "source": "owner",
        "words": None,
        "to_check": False,
        "value": None,
    }
    assert draft["open_items"] == []


async def test_only_a_template_of_the_file_and_its_lengths_are_accepted(
    diary: Diary,
) -> None:
    color = str(diary.color)
    for body, kind in (
        ({"template": "nothing_like_it"}, "unknown"),
        ({"lengths": [{"service_id": color, "minutes": 90}]}, "unknown"),
        (
            {
                "template": "hair_salon",
                "lengths": [{"service_id": color, "minutes": 91}],
            },
            "not_in_template",
        ),
        (
            {
                "template": "hair_salon",
                "lengths": [{"service_id": str(uuid.uuid4()), "minutes": 90}],
            },
            "unknown",
        ),
    ):
        refused = await diary.call("POST", "/draft", body)
        assert code(refused) == (422, "validation_error", [kind]), body
    assert draft_rows(diary) == []


# --- answering -----------------------------------------------------------------------


async def test_an_answer_is_a_whole_valid_value_or_nothing(diary: Diary) -> None:
    noa, _ = team(diary)
    add_policy(diary)
    await make(diary)
    before = draft_rows(diary)
    hours, services = f"hours:{noa}", f"services:{noa}"
    color = f"length:{diary.color}"
    cut = str(diary.cut)
    for item, body in (
        (hours, {"hours": []}),
        (hours, {"hours": [{"weekday": 1}]}),
        (hours, {"hours": [*MONDAY, *MONDAY]}),
        (hours, {"minutes": 30}),
        (hours, {"hours": MONDAY, "minutes": 30}),
        (hours, {}),
        (services, {"service_ids": []}),
        (services, {"service_ids": [str(uuid.uuid4())]}),
        (services, {"service_ids": [cut, cut]}),
        ("cancel", {"minutes": None}),
        ("cancel", {"minutes": 20161}),
        (color, {"minutes": 0}),
        (color, {"minutes": 1441}),
        (color, {"service_ids": [cut]}),
    ):
        refused = await diary.call("PUT", f"/draft/items/{item}", body)
        assert code(refused)[:2] == (422, "validation_error"), (item, body)
    for item in (
        f"hours:{uuid.uuid4()}",
        f"length:{diary.cut}",  # it has a length already
        "hours:nobody",
        "nothing",
    ):
        refused = await diary.call("PUT", f"/draft/items/{item}", {"hours": MONDAY})
        assert code(refused)[:2] == (404, "not_found"), item
    assert draft_rows(diary) == before
    draft = await answer(diary, hours, hours=MONDAY)
    person = next(p for p in draft["people"] if p["employee_id"] == noa)
    assert person["hours"] == {
        "id": hours,
        "source": "owner",
        "words": None,
        "to_check": False,
        "value": [{**MONDAY[0], "part_of_day": False}],
    }
    assert hours not in [i["id"] for i in draft["open_items"]]
    assert diary_rows(diary) == []


async def test_a_person_left_out_blocks_nothing_and_comes_back(diary: Diary) -> None:
    noa, dana = team(diary)
    await make(diary)
    draft = await diary.ok("PUT", f"/draft/people/{dana}", {"included": False})
    assert {i["id"] for i in draft["open_items"]} == {
        f"hours:{noa}",
        f"services:{noa}",
        f"length:{diary.color}",
    }
    assert [p["included"] for p in draft["people"] if p["employee_id"] == dana] == [
        False
    ]
    draft = await diary.ok("PUT", f"/draft/people/{dana}", {"included": True})
    assert len(draft["open_items"]) == 5
    refused = await diary.call(
        "PUT", f"/draft/people/{uuid.uuid4()}", {"included": False}
    )
    assert code(refused)[:2] == (404, "not_found")


async def test_an_item_whose_subject_left_the_brain_blocks_no_more(
    diary: Diary,
) -> None:
    noa, dana = team(diary)
    add_policy(diary)
    await make(diary)
    await answer(diary, f"services:{noa}", service_ids=[str(diary.color)])
    sql = diary.target.sql
    where = f"where business_id = '{diary.business}'"
    sql(f"delete from public.employees {where} and id = '{dana}'")
    sql(f"delete from public.policies {where}")
    sql(f"update public.services set duration_minutes = 30 {where}")
    draft = (await status(diary))["draft"]
    assert [i["id"] for i in draft["open_items"]] == [f"hours:{noa}"]
    assert (draft["cancel"], draft["lengths"]) == (None, [])
    # A chosen treatment that left the Brain reopens the item it was the whole of.
    sql(f"delete from public.services {where} and id = '{diary.color}'")
    draft = (await status(diary))["draft"]
    assert {i["id"] for i in draft["open_items"]} == {
        f"hours:{noa}",
        f"services:{noa}",
    }


# --- the refusals --------------------------------------------------------------------


@pytest.mark.parametrize("path", ["answers", "leaving_out", "discard"])
async def test_the_switch_and_the_confirm_wait_for_every_item(
    diary: Diary, path: str
) -> None:
    noa, dana = team(diary)
    draft = await make(diary)
    expected = {item["id"]: item["kind"] for item in draft["open_items"]}
    refused = (409, "diary_draft_unchecked", expected)
    assert refusal(await diary.call("POST", "/draft/confirm")) == refused
    assert refusal(await diary.call("PUT", "/mode", {"mode": "own"})) == refused
    assert diary_rows(diary) == []
    if path == "answers":
        await answer_all(diary, draft)
    elif path == "leaving_out":
        for person in (noa, dana):
            await diary.ok("PUT", f"/draft/people/{person}", {"included": False})
        await answer(diary, f"length:{diary.color}", minutes=30)
    else:
        assert (await diary.call("POST", "/draft/discard")).status_code == 204
    assert (await diary.ok("PUT", "/mode", {"mode": "own"}))["mode"] == "own"


# --- confirming ----------------------------------------------------------------------


async def test_confirming_writes_the_team_and_the_rules_once(diary: Diary) -> None:
    noa, dana = team(diary)
    add_policy(diary)
    color = str(diary.color)
    draft = await make(diary, template="hair_salon")
    await answer_all(diary, draft)
    done = await diary.ok("POST", "/draft/confirm")
    assert done == {
        "added": [
            {"employee_id": dana, "name": "דנה"},
            {"employee_id": noa, "name": "נועה"},
        ],
        "already_there": [],
        "rules_changed": ["cancel_until_minutes", "questions", "template"],
        "lengths": [{"service_id": color, "minutes": 45}],
    }
    staff = (await diary.ok("GET", "/staff"))["staff"]
    assert [
        (s["employee_id"], s["name"], s["service_ids"], s["hours"]) for s in staff
    ] == [
        (dana, "דנה", [str(diary.cut)], MONDAY),
        (noa, "נועה", [str(diary.cut)], MONDAY),
    ]
    settings = await diary.ok("GET", "/settings")
    assert (settings["mode"], settings["template"]) == ("google", "hair_salon")
    assert settings["cancel_until_minutes"] == 180
    # Confirming again adds nothing, and finishes the lengths not yet in the Brain.
    again = await diary.ok("POST", "/draft/confirm")
    assert again == {**done, "added": [], "rules_changed": []}
    assert len((await diary.ok("GET", "/staff"))["staff"]) == 2
    diary.target.sql(
        "update public.services set duration_minutes = 20 "
        f"where business_id = '{diary.business}' and id = '{color}'"
    )
    assert (await diary.ok("POST", "/draft/confirm"))["lengths"] == []
    found = await status(diary)
    assert (found["offer"], found["state"]) == (False, "confirmed")
    assert found["draft"]["open_items"] == []
    assert [p["already_there"] for p in found["draft"]["people"]] == [True, True]
    assert (await make(diary))["state"] == "confirmed"
    refused = await diary.call("PUT", f"/draft/people/{noa}", {"included": False})
    assert code(refused)[:2] == (404, "not_found")
    assert (await diary.ok("PUT", "/mode", {"mode": "own"}))["mode"] == "own"


async def test_two_confirms_at_once_add_each_person_once(diary: Diary) -> None:
    team(diary)
    await answer_all(diary, await make(diary))
    answers = await asyncio.gather(
        *(diary.call("POST", "/draft/confirm") for _ in range(2))
    )
    assert [a.status_code for a in answers] == [200, 200]
    assert sorted(len(a.json()["added"]) for a in answers) == [0, 2]
    assert len((await diary.ok("GET", "/staff"))["staff"]) == 2


async def test_a_person_already_in_the_diary_is_never_touched(diary: Diary) -> None:
    noa, dana = team(diary)
    michal = add_employee(diary, "מיכל")
    # There before the draft, linked, under another name: no items.
    await diary.ok("POST", "/staff", {"name": "נועה כ", "employee_id": noa})
    draft = await make(diary)
    there = next(p for p in draft["people"] if p["employee_id"] == noa)
    assert (there["already_there"], there["hours"], there["services"]) == (
        True,
        None,
        None,
    )
    assert f"hours:{noa}" not in [i["id"] for i in draft["open_items"]]
    await answer_all(diary, draft)
    # Added meanwhile, unlinked, with the same name; a rule and a length set meanwhile.
    await diary.ok("POST", "/staff", {"name": " דנה ", "hours": EVERY_DAY})
    await diary.ok("PUT", "/settings", {"gap_minutes": 20})
    diary.target.sql(
        "update public.services set duration_minutes = 75 "
        f"where business_id = '{diary.business}' and id = '{diary.color}'"
    )
    before = await diary.ok("GET", "/staff")
    done = await diary.ok("POST", "/draft/confirm")
    assert [p["employee_id"] for p in done["added"]] == [michal]
    assert {p["employee_id"] for p in done["already_there"]} == {noa, dana}
    assert (done["rules_changed"], done["lengths"]) == ([], [])
    staff = (await diary.ok("GET", "/staff"))["staff"]
    assert [s for s in staff if s["name"] != "מיכל"] == before["staff"]
    assert (await diary.ok("GET", "/settings"))["gap_minutes"] == 20


@pytest.fixture
async def one_person(
    throwaway: Target,
    auth_users: AuthUsers,
) -> AsyncIterator[Diary]:
    settings = throwaway.settings.model_copy(
        update={"app_env": "local", "diary_staff_limit": 1}
    )
    async for made in serve(settings, throwaway, auth_users):
        yield made


async def test_a_failure_in_the_middle_writes_nothing(one_person: Diary) -> None:
    team(one_person)
    await answer_all(one_person, await make(one_person, template="hair_salon"))
    before = draft_rows(one_person)
    refused = await one_person.call("POST", "/draft/confirm")
    assert code(refused)[:2] == (409, "entry_limit_reached")
    assert diary_rows(one_person) == []
    assert draft_rows(one_person) == before


async def test_fifty_people_are_confirmed_in_one_request(diary: Diary) -> None:
    diary.target.sql(
        "insert into public.employees (business_id, name) select "
        f"'{diary.business}', 'P' || n from generate_series(1, 50) n"
    )
    draft = await make(diary)
    week = [
        {"weekday": day, "starts_at": start, "ends_at": end}
        for day in range(7)
        for start, end in (("09:00", "13:00"), ("14:00", "18:00"))
    ]
    # The answers go straight to the row: the route's write limit is not the point.
    items = {
        "people": [
            {
                "employee_id": person["employee_id"],
                "hours": {"source": "owner", "to_check": False, "value": week},
                "services": {
                    "source": "owner",
                    "to_check": False,
                    "value": [str(diary.cut), str(diary.color)],
                },
            }
            for person in draft["people"]
        ],
        "lengths": [
            {
                "service_id": str(diary.color),
                "source": "owner",
                "to_check": False,
                "value": 60,
            }
        ],
    }
    diary.target.sql(
        f"update public.diary_drafts set items = '{json.dumps(items)}' "
        f"where business_id = '{diary.business}'"
    )
    done = await diary.ok("POST", "/draft/confirm")
    assert len(done["added"]) == 50


async def test_every_quote_is_cleared_by_a_no_a_discard_and_a_confirm(
    diary: Diary,
) -> None:
    noa, _ = team(diary)
    add_policy(diary)

    def read_item(value: Any) -> Json:
        """An item as the reading will store it (a later step)."""
        return {"source": "read", "words": NOTE, "to_check": False, "value": value}

    days = [{"weekday": 1, "starts_at": "09:00", "ends_at": "17:00"}]
    items = {
        "people": [
            {
                "employee_id": noa,
                "hours": read_item(days),
                "services": read_item([str(diary.cut)]),
            }
        ],
        "cancel": read_item(180),
        "lengths": [{"service_id": str(diary.color), **read_item(30)}],
    }

    def quote() -> None:
        diary.target.sql(
            f"update public.diary_drafts set items = '{json.dumps(items)}' "
            f"where business_id = '{diary.business}'"
        )
        assert NOTE in draft_rows(diary)[0]

    for path in ("discard", "decline"):
        await make(diary)
        quote()
        await diary.call("POST", f"/draft/{path}")
        assert NOTE not in draft_rows(diary)[0], path
    await make(diary)
    quote()
    draft = (await status(diary))["draft"]
    assert (draft["cancel"]["source"], draft["cancel"]["words"]) == ("read", NOTE)
    for item in draft["open_items"]:
        kind = item["kind"]
        value = {"hours": MONDAY} if kind == "hours" else None
        await answer(diary, item["id"], **(value or {"service_ids": [str(diary.cut)]}))
    await diary.ok("POST", "/draft/confirm")
    (row,) = draft_rows(diary)
    assert row.startswith("confirmed ") and NOTE not in row


# --- who, and what is written down ---------------------------------------------------


async def test_only_an_owner_or_an_administrator_has_anything_to_do_with_it(
    diary: Diary,
) -> None:
    noa, _ = team(diary)
    await make(diary)
    calls: tuple[tuple[str, str, Json | None], ...] = (
        ("GET", "/draft", None),
        ("POST", "/draft", {}),
        ("PUT", f"/draft/items/hours:{noa}", {"hours": MONDAY}),
        ("PUT", f"/draft/people/{noa}", {"included": False}),
        ("POST", "/draft/decline", None),
        ("POST", "/draft/discard", None),
        ("POST", "/draft/confirm", None),
    )
    for role in ("viewer", "operator"):
        diary.role(role)
        for method, path, body in calls:
            refused = await diary.call(method, path, body)
            assert code(refused)[:2] == (403, "forbidden"), (role, method, path)
    stranger = diary.users[1]
    for method, path, body in calls:
        refused = await diary.call(method, path, body, user=stranger)
        assert code(refused)[:2] == (404, "not_found"), (method, path)
    diary.role("administrator")
    assert (await status(diary))["state"] == "open"


async def test_each_step_is_audited_with_codes_only_and_no_note_is_logged(
    diary: Diary, caplog: pytest.LogCaptureFixture
) -> None:
    _, dana = team(diary)
    add_policy(diary)
    caplog.set_level(logging.DEBUG)
    draft = await make(diary, template="hair_salon")
    await diary.ok("PUT", f"/draft/people/{dana}", {"included": False})
    await answer(diary, "cancel", minutes=120)
    await diary.call("POST", "/draft/discard")
    await diary.call("POST", "/draft/decline")
    draft = await make(diary)
    refused = await diary.call("POST", "/draft/confirm")
    await answer_all(diary, draft)
    await diary.ok("POST", "/draft/confirm")
    events = diary.audits()
    drafts = [(a, p) for a, p in events if a.startswith("diary_draft.")]
    assert [action for action, _ in drafts][:6] == [
        "diary_draft.made",
        "diary_draft.person_set",
        "diary_draft.item_answered",
        "diary_draft.discarded",
        "diary_draft.declined",
        "diary_draft.made",
    ]
    assert drafts[0][1] == {"template": "hair_salon", "reading": "nothing"}
    assert drafts[1][1] == {"included": False}
    assert drafts[2][1] == {"kind": "cancel"}
    assert drafts[-1] == (
        "diary_draft.confirmed",
        {"added": 2, "already_there": 0, "rules": 1},
    )
    said = json.dumps(events, ensure_ascii=False) + caplog.text + refused.text
    for secret in (NOTE, STATEMENT, "נועה"):
        assert secret not in said
