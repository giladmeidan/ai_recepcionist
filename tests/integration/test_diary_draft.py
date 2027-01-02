"""The diary the setup offers (T351), over HTTP and in the database, on the diary tests'
app and clock. Most tests run with no model wired, so every hours, treatments and cancel
item starts empty; the reading's tests give the app a scripted model."""

# The imported fixtures are used by name, as pytest wants them.
# ruff: noqa: F811

import asyncio
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from aibos_api.modules.diary.templates import load_templates
from aibos_api.modules.llm import (
    ModelRefused,
    ProviderTimeout,
    SpendLimitReached,
)
from aibos_api.modules.llm.fake import ScriptedLLM, scripted_reply

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_diary import (
    EVERY_DAY,
    PRESS,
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


async def test_a_no_from_an_old_page_leaves_an_open_draft_as_it_is(
    diary: Diary,
) -> None:
    team(diary)
    draft = await answer(
        diary, (await make(diary))["open_items"][0]["id"], hours=MONDAY
    )
    assert (await diary.call("POST", "/draft/decline")).status_code == 204
    found = await status(diary)
    assert (found["state"], found["draft"]) == ("open", draft)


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
        "failed",  # there is a note and a policy to read, and no model is wired
    )
    people = {person["employee_id"]: person for person in draft["people"]}
    empty: Json = {"source": None, "words": None, "to_check": True, "value": []}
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


# --- the reading ---------------------------------------------------------------------

DAYS_NOTE = "עובדת ב׳, ד׳ ו-ה׳"


def read_answer(**cancel: Any) -> Any:
    """What a well-behaved model says of `team_with_days`: person 1 is דנה (no text of
    her own is sent but her specialties), person 2 is נועה."""
    days = [
        {"weekday": d, "starts_at": None, "ends_at": None, "part_of_day": False}
        for d in (1, 3, 4)
    ]
    return scripted_reply(
        json.dumps(
            {
                "people": [
                    {
                        "employee": 1,
                        "hours": {"words": DAYS_NOTE, "days": days},
                        "services": None,
                    },
                    {
                        "employee": 2,
                        "hours": {"words": DAYS_NOTE, "days": days},
                        "services": {"words": "צבע", "treatments": [1, 9]},
                    },
                ],
                "cancel": {
                    "words": STATEMENT,
                    "amount": 3,
                    "unit": "hours",
                    **cancel,
                },
            },
            ensure_ascii=False,
        )
    )


def team_with_days(diary: Diary) -> tuple[str, str]:
    """דנה with specialties only, נועה with her days and specialties."""
    dana = add_employee(diary, "דנה")
    noa = add_employee(diary, "נועה", DAYS_NOTE)
    diary.target.sql(
        "update public.employees set specialties = 'תספורות' "
        f"where business_id = '{diary.business}' and id = '{dana}'"
    )
    diary.target.sql(
        "update public.employees set specialties = 'צבע' "
        f"where business_id = '{diary.business}' and id = '{noa}'"
    )
    add_policy(diary)
    return noa, dana


@asynccontextmanager
async def reading_with(
    target: Target,
    users: AuthUsers,
    *script: Any,
    **more: Any,
) -> AsyncIterator[tuple[Diary, ScriptedLLM]]:
    model = ScriptedLLM(list(script))
    settings = target.settings.model_copy(update={"app_env": "local", **more})
    served = serve(settings, target, users, llm=model)
    try:
        yield await anext(served), model
    finally:
        await served.aclose()  # type: ignore[attr-defined]


def set_entry(diary: Diary, table: str, value: str, where: str) -> None:
    diary.target.sql(
        f"update public.{table} set {value} "
        f"where business_id = '{diary.business}' and {where}"
    )


def logged(caplog: pytest.LogCaptureFixture) -> str:
    """Every log record with all it carries, not only its message."""
    return "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)


def calls(diary: Diary) -> list[str]:
    return diary.target.sql(
        "select purpose || ':' || outcome from public.llm_calls "
        f"where business_id = '{diary.business}' order by created_at"
    )


def person_of(draft: Json, employee: str) -> Json:
    return next(p for p in draft["people"] if p["employee_id"] == employee)


async def test_what_the_notes_say_is_read_once_and_is_to_check(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    async with reading_with(throwaway, auth_users, read_answer()) as (diary, model):
        noa, dana = team_with_days(diary)
        made = await diary.call("POST", "/draft", {})
        assert made.status_code == 201, made.text
        draft = made.json()
        assert draft["reading"] == "done"
        noas = person_of(draft, noa)
        assert noas["hours"] == {
            "id": f"hours:{noa}",
            "source": "read",
            "words": DAYS_NOTE,
            "to_check": True,
            "value": [
                {"weekday": d, "starts_at": None, "ends_at": None, "part_of_day": False}
                for d in (1, 3, 4)
            ],
        }
        assert (noas["services"]["words"], noas["services"]["value"]) == (
            "צבע",
            [str(diary.color)],
        )
        # Words in another person's note are not hers: nothing is filled in for her.
        danas = person_of(draft, dana)
        assert (danas["hours"]["source"], danas["hours"]["value"]) == (None, [])
        assert (draft["cancel"]["value"], draft["cancel"]["words"]) == (180, STATEMENT)
        assert {i["id"] for i in draft["open_items"]} >= {
            f"hours:{noa}",
            f"services:{noa}",
            "cancel",
        }
        assert diary_rows(diary) == []
        assert calls(diary) == ["diary_notes_read:ok"]
        sent = str(model.requests[0].messages[0].content)
        assert '<treatment n="1">צבע</treatment>' in sent and "נועה" not in sent
        again = await diary.call("POST", "/draft", {})
        assert (again.status_code, again.json()) == (200, draft)
        assert len(model.requests) == 1


async def test_a_read_item_whose_words_left_the_brain_is_empty_and_to_check(
    throwaway: Target, auth_users: AuthUsers, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with reading_with(throwaway, auth_users, read_answer()) as (diary, _):
        noa, dana = team_with_days(diary)
        draft = await make(diary)
        assert person_of(draft, noa)["hours"]["words"] == DAYS_NOTE
        assert draft["cancel"]["words"] == STATEMENT
        assert DAYS_NOTE not in logged(caplog) and STATEMENT not in logged(caplog)
        newer = "ביטול עד שעתיים לפני התור"
        set_entry(diary, "employees", "notes = 'עובדת ג'", f"id = '{noa}'")
        set_entry(diary, "policies", f"statement = '{newer}'", "topic = 'cancellation'")
        found = (await status(diary))["draft"]
        noas = person_of(found, noa)
        assert noas["hours"] == {
            "id": f"hours:{noa}",
            "source": None,
            "words": None,
            "to_check": True,
            "value": [],
        }
        # Her items were read against her notes and specialties together.
        assert noas["services"]["source"] is None
        assert (found["cancel"]["value"], found["cancel"]["words"]) == (None, None)
        assert found["cancel"]["statement"] == newer
        open_ids = {item["id"] for item in found["open_items"]}
        assert {f"hours:{noa}", "cancel"} <= open_ids
        refused = await diary.call("POST", "/draft/confirm")
        assert refused.status_code == 409
        # The next write takes the old words out of the row.
        await diary.ok("PUT", f"/draft/people/{dana}", {"included": False})
        (row,) = draft_rows(diary)
        assert DAYS_NOTE not in row and STATEMENT not in row


def fingerprints(diary: Diary) -> list[str]:
    """The fingerprints the draft's row holds."""
    (row,) = draft_rows(diary)
    return re.findall(r"[0-9a-f]{64}", row)


async def test_a_sentence_added_to_a_text_opens_what_was_checked_against_it(
    throwaway: Target, auth_users: AuthUsers, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with reading_with(throwaway, auth_users, read_answer()) as (diary, _):
        noa, dana = team_with_days(diary)
        draft = await make(diary)
        for item in draft["open_items"]:
            if item["id"] in (f"services:{noa}", "cancel"):
                value: Json = {"service_ids": [str(diary.cut)]}
                if item["id"] == "cancel":
                    value = {"minutes": 120}
                draft = await answer(diary, item["id"], **value)
        for person in (noa, dana):  # דנה's hours never had words
            draft = await answer(diary, f"hours:{person}", hours=MONDAY)
        draft = await answer(diary, f"services:{dana}", service_ids=[str(diary.cut)])
        for item in [i for i in draft["open_items"] if i["kind"] == "length"]:
            draft = await answer(diary, item["id"], minutes=45)
        assert draft["open_items"] == []
        kept = fingerprints(diary)
        assert len(kept) == 5  # two items of each person, and the cancel limit
        # White space alone is no change.
        spaced = DAYS_NOTE.replace(" ", "\n", 1)
        set_entry(diary, "employees", f"notes = '{spaced}'", f"id = '{noa}'")
        assert (await status(diary))["draft"]["open_items"] == []
        added = f"{DAYS_NOTE}. מהחודש כבר לא עובדת כאן."
        set_entry(diary, "employees", f"notes = '{added}'", f"id = '{noa}'")
        set_entry(diary, "employees", "notes = 'בחופשה'", f"id = '{dana}'")
        response = await diary.call("GET", "/draft")
        found = response.json()["draft"]
        assert {item["id"] for item in found["open_items"]} == {
            f"hours:{noa}",
            f"services:{noa}",
            f"hours:{dana}",
            f"services:{dana}",
        }
        hours = person_of(found, noa)["hours"]
        assert (hours["source"], hours["words"], hours["value"]) == (
            "owner",
            None,
            [{**MONDAY[0], "part_of_day": False}],
        )
        refused = await diary.call("POST", "/draft/confirm")
        assert refused.status_code == 409 and diary_rows(diary) == []
        # The fingerprint stays in the row: in no answer, log or audit event.
        said = response.text + refused.text + logged(caplog)
        said += json.dumps(diary.audits())
        assert "basis" not in response.text
        assert not any(one in said for one in kept)
        for item in found["open_items"]:
            value = {"service_ids": [str(diary.cut)]}
            if item["kind"] == "hours":
                value = {"hours": MONDAY}
            await answer(diary, item["id"], **value)
        await diary.ok("POST", "/draft/confirm")
        assert fingerprints(diary) == []


async def test_a_changed_policy_empties_the_cancel_limit_the_owner_gave(
    diary: Diary,
) -> None:
    team(diary)
    add_policy(diary)
    await make(diary)
    await answer(diary, "cancel", minutes=120)
    newer = f"{STATEMENT}. ובסופי שבוע יום לפני."
    set_entry(diary, "policies", f"statement = '{newer}'", "topic = 'cancellation'")
    found = (await status(diary))["draft"]
    assert found["cancel"] == {
        "id": "cancel",
        "source": None,
        "words": None,
        "to_check": True,
        "value": None,
        "statement": newer,
    }
    assert "cancel" in {item["id"] for item in found["open_items"]}
    again = await answer(diary, "cancel", minutes=1440)
    assert (again["cancel"]["value"], again["cancel"]["to_check"]) == (1440, False)


async def test_an_answer_reopens_when_the_words_beside_it_are_gone(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    async with reading_with(throwaway, auth_users, read_answer()) as (diary, _):
        noa, dana = team_with_days(diary)
        await make(diary)
        await answer(diary, f"hours:{noa}", hours=MONDAY)
        await answer(diary, f"hours:{dana}", hours=MONDAY)  # never had words
        await answer(diary, "cancel", minutes=120)
        set_entry(diary, "employees", "notes = null", f"id = '{noa}'")
        diary.target.sql(
            f"delete from public.policies where business_id = '{diary.business}'"
        )
        found = (await status(diary))["draft"]
        hours = person_of(found, noa)["hours"]
        assert (hours["source"], hours["words"], hours["to_check"]) == (
            "owner",
            None,
            True,
        )
        assert hours["value"] == [{**MONDAY[0], "part_of_day": False}]
        assert person_of(found, dana)["hours"]["to_check"] is False
        assert found["cancel"] is None
        # A deleted policy's words leave the row at the next write.
        await answer(diary, f"hours:{noa}", hours=MONDAY)
        (row,) = draft_rows(diary)
        assert STATEMENT not in row and DAYS_NOTE not in row
        assert person_of((await status(diary))["draft"], noa)["hours"]["to_check"] is (
            False
        )


async def test_a_treatment_gone_while_the_model_works_drops_only_its_length(
    throwaway: Target, auth_users: AuthUsers, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with reading_with(throwaway, auth_users, read_answer()) as (diary, model):
        team_with_days(diary)
        send = model._script.send

        async def meanwhile(request: Any, name: str) -> Any:
            diary.target.sql(f"delete from public.services where id = '{diary.color}'")
            return await send(request, name)

        monkeypatch.setattr(model._script, "send", meanwhile)
        length = {"service_id": str(diary.color), "minutes": 90}
        made = await diary.call(
            "POST", "/draft", {"template": "hair_salon", "lengths": [length]}
        )
        assert made.status_code == 201, made.text
        assert made.json()["lengths"] == []


async def test_words_gone_by_the_time_it_is_stored_fill_nothing(
    throwaway: Target, auth_users: AuthUsers, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with reading_with(throwaway, auth_users, read_answer()) as (diary, model):
        noa, _ = team_with_days(diary)
        send, idle = model._script.send, []

        async def meanwhile(request: Any, name: str) -> Any:
            idle.extend(
                diary.target.sql(
                    "select count(*) from pg_stat_activity where datname = "
                    "current_database() and state like 'idle in transaction%'"
                )
            )
            diary.target.sql(
                "update public.employees set notes = 'עובדת ג' "
                f"where business_id = '{diary.business}' and id = '{noa}'"
            )
            return await send(request, name)

        monkeypatch.setattr(model._script, "send", meanwhile)
        draft = await make(diary)
        assert idle == ["0"]  # no transaction is held while the model works
        assert person_of(draft, noa)["hours"]["source"] is None
        assert person_of(draft, noa)["services"]["source"] == "read"


async def test_two_presses_at_once_read_once_and_leave_one_draft(
    throwaway: Target, auth_users: AuthUsers, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with reading_with(throwaway, auth_users, read_answer()) as (diary, model):
        team_with_days(diary)
        send = model._script.send

        async def slowly(request: Any, name: str) -> Any:
            await asyncio.sleep(0.3)
            return await send(request, name)

        monkeypatch.setattr(model._script, "send", slowly)
        answers = await asyncio.gather(
            *(diary.call("POST", "/draft", {}) for _ in range(2))
        )
        assert sorted(a.status_code for a in answers) == [200, 201]
        assert answers[0].json() == answers[1].json()
        assert len(model.requests) == 1
        assert len(draft_rows(diary)) == 1


@pytest.mark.parametrize(
    ("script", "limits", "reading", "called"),
    [
        (ProviderTimeout(f"slow {NOTE}"), {}, "failed", 1),
        (ModelRefused(f"no {NOTE}"), {}, "failed", 1),
        (scripted_reply(f'{{"people": "{NOTE}"}}'), {}, "failed", 1),
        (SpendLimitReached("over"), {}, "spend_limit", 1),
        (None, {"diary_draft_daily_cap_usd": 0.0}, "spend_limit", 0),
    ],
    ids=["timeout", "refused", "invalid", "account_limit", "cap"],
)
async def test_with_no_reading_the_draft_holds_what_code_knows(
    throwaway: Target,
    auth_users: AuthUsers,
    caplog: pytest.LogCaptureFixture,
    script: Any,
    limits: Json,
    reading: str,
    called: int,
) -> None:
    caplog.set_level(logging.DEBUG)
    replies = [] if script is None else [script]
    async with reading_with(throwaway, auth_users, *replies, **limits) as (
        diary,
        model,
    ):
        team(diary)
        add_policy(diary)
        color = str(diary.color)
        made = await diary.call(
            "POST",
            "/draft",
            {
                "template": "hair_salon",
                "lengths": [{"service_id": color, "minutes": 90}],
            },
        )
        assert made.status_code == 201, made.text
        draft = made.json()
        assert draft["reading"] == reading
        assert all(p["hours"]["source"] is None for p in draft["people"])
        assert draft["lengths"][0]["value"] == 90
        assert len(model.requests) == called
        said = "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
        said += json.dumps(diary.audits(), ensure_ascii=False)
        for secret in (NOTE, STATEMENT, "נועה"):
            assert secret not in said


@pytest.mark.parametrize(("spent", "called"), [("0.11", 0), ("0.09", 1)])
async def test_the_cap_counts_what_was_spent_before(
    throwaway: Target, auth_users: AuthUsers, spent: str, called: int
) -> None:
    async with reading_with(
        throwaway, auth_users, read_answer(), diary_draft_daily_cap_usd=0.1
    ) as (diary, model):
        team_with_days(diary)
        diary.target.sql(
            "insert into public.llm_calls (business_id, provider, requested_model, "
            "prompt_version, purpose, input_tokens, output_tokens, "
            "cache_read_tokens, cache_creation_tokens, cost_usd, latency_ms, "
            f"outcome) values ('{diary.business}', 'anthropic', 'claude-haiku-5-5', "
            f"'diary-notes-v1', 'diary_notes_read', 1, 1, 0, 0, {spent}, 1, 'ok')"
        )
        draft = await make(diary)
        assert len(model.requests) == called
        assert draft["reading"] == ("done" if called else "spend_limit")


async def test_with_nothing_to_read_and_for_a_refused_request_no_model_is_asked(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    async with reading_with(throwaway, auth_users) as (diary, model):
        add_employee(diary, "נועה")
        noted = add_employee(diary, "דנה", NOTE)
        # In the diary already: no item, so nothing of theirs is sent.
        await diary.ok("POST", "/staff", {"name": "דנה", "employee_id": noted})
        assert (await make(diary))["reading"] == "nothing"
        await diary.call("POST", "/draft/discard")
        add_employee(diary, "מיכל", NOTE)
        refused = await diary.call("POST", "/draft", {"template": "nothing_like_it"})
        assert code(refused)[:2] == (422, "validation_error")
        diary.role("viewer")
        assert code(await diary.call("POST", "/draft", {}))[:2] == (403, "forbidden")
        stranger = await diary.call("POST", "/draft", {}, user=diary.users[1])
        assert code(stranger)[:2] == (404, "not_found")
        assert model.requests == [] and calls(diary) == []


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
    assert refusal(await diary.call("GET", "/switch")) == refused
    assert refusal(await diary.call("POST", "/switch", PRESS)) == refused
    assert diary_rows(diary) == []
    if path == "answers":
        await answer_all(diary, draft)
    elif path == "leaving_out":
        for person in (noa, dana):
            await diary.ok("PUT", f"/draft/people/{person}", {"included": False})
        await answer(diary, f"length:{diary.color}", minutes=30)
    else:
        assert (await diary.call("POST", "/draft/discard")).status_code == 204
    await diary.person("עדי")
    assert (await diary.switch())["settings"]["mode"] == "own"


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
    assert (await diary.switch())["settings"]["mode"] == "own"


async def test_a_confirm_keeps_the_rules_the_owner_set(diary: Diary) -> None:
    team(diary)
    await diary.ok("PUT", "/settings", {"gap_minutes": 25, "cancel_until_minutes": 60})
    await answer_all(diary, await make(diary, template="hair_salon"))
    done = await diary.ok("POST", "/draft/confirm")
    assert done["rules_changed"] == ["questions", "template"]
    settings = await diary.ok("GET", "/settings")
    assert (settings["gap_minutes"], settings["cancel_until_minutes"]) == (25, 60)


async def test_with_a_template_chosen_the_draft_s_template_changes_no_rule(
    diary: Diary,
) -> None:
    team(diary)
    add_policy(diary)
    chosen = next(t for t in load_templates().templates if t.id == "barbershop")
    rules = chosen.rules.model_dump(mode="json")
    await diary.ok("PUT", "/settings", {**rules, "template": "barbershop"})
    before = await diary.ok("GET", "/settings")
    await answer_all(diary, await make(diary, template="hair_salon"))
    done = await diary.ok("POST", "/draft/confirm")
    # Only the checked cancel limit, which the owner had not changed, is written.
    assert done["rules_changed"] == ["cancel_until_minutes"]
    after = await diary.ok("GET", "/settings")
    assert after == {**before, "cancel_until_minutes": 180}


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


async def test_every_quote_is_cleared_by_a_discard_and_a_confirm(
    diary: Diary,
) -> None:
    noa, _ = team(diary)
    add_policy(diary)

    def read_item(value: Any, words: str = NOTE) -> Json:
        """An item as the reading stores it."""
        return {"source": "read", "words": words, "to_check": False, "value": value}

    days = [{"weekday": 1, "starts_at": "09:00", "ends_at": "17:00"}]
    items = {
        "people": [
            {
                "employee_id": noa,
                "hours": read_item(days),
                "services": read_item([str(diary.cut)]),
            }
        ],
        "cancel": read_item(180, STATEMENT),
        "lengths": [{"service_id": str(diary.color), **read_item(30)}],
    }

    def quote() -> None:
        diary.target.sql(
            f"update public.diary_drafts set items = '{json.dumps(items)}' "
            f"where business_id = '{diary.business}'"
        )
        assert NOTE in draft_rows(diary)[0]

    await make(diary)
    quote()
    for path in ("discard", "decline"):  # "Stay with Google" after it adds nothing
        await diary.call("POST", f"/draft/{path}")
        assert NOTE not in draft_rows(diary)[0], path
        assert STATEMENT not in draft_rows(diary)[0], path
    await make(diary)
    quote()
    draft = (await status(diary))["draft"]
    assert (draft["cancel"]["source"], draft["cancel"]["words"]) == ("read", STATEMENT)
    for item in draft["open_items"]:
        kind = item["kind"]
        value: Json = {"service_ids": [str(diary.cut)]}
        if kind == "hours":
            value = {"hours": MONDAY}
        await answer(diary, item["id"], **value)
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
    assert drafts[0][1] == {"template": "hair_salon", "reading": "failed"}
    assert drafts[1][1] == {"included": False}
    assert drafts[2][1] == {"kind": "cancel"}
    assert drafts[-1] == (
        "diary_draft.confirmed",
        {"added": 2, "already_there": 0, "rules": 1},
    )
    said = json.dumps(events, ensure_ascii=False) + logged(caplog) + refused.text
    for secret in (NOTE, STATEMENT, "נועה"):
        assert secret not in said
