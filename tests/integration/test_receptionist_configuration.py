"""The receptionist's configuration (T301 step 1), through HTTP on a throwaway
database.

What a caller of `PUT /brain/configuration` gets, what is in the tables afterwards (one
`receptionist_configuration` row, one `proposals` row per save, the audit events), the
undo of a save, who may write it, and what the table itself refuses (the models and the
checks of the migration say the same thing; this file holds both to it). The
wrong-business answers and the job role's refusal of the kind are the tenant-isolation
suite's; what a publish does with it is `test_snapshots.py`'s.
"""

import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from aibos_api.app import create_app
from aibos_api.modules.brain.models import ConfigurationData

from tests.integration.test_brain import events, sessions
from tests.integration.test_brain_routes import (
    Json,
    Salon,
    http,
    refused,
    salon,
)
from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    throwaway,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t301c_"
CHECK, UNIQUE, NOT_NULL = "23514", "23505", "23502"
TABLE = "receptionist_configuration"

DEFAULTS: Json = {
    "take_message": True,
    "handoff": True,
    "capture_lead": False,
    "book": False,
    "upselling": False,
    "outside_hours": "as_usual",
    "handoff_rules": [
        {"condition": "asks_for_person", "action": "hand_off"},
        {"condition": "complaint", "action": "hand_off"},
    ],
}
CHOSEN: Json = {
    "take_message": True,
    "handoff": False,
    "capture_lead": True,
    "book": True,
    "upselling": True,
    "outside_hours": "message_only",
    "handoff_rules": [
        {"condition": "unknown_answer", "action": "take_message"},
        {"condition": "booking_failed", "action": "hand_off"},
    ],
}


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t301c_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


def proposal_rows(salon: Salon) -> list[Json]:
    return [
        json.loads(line)
        for line in salon.target.sql(
            "select to_jsonb(p) from public.proposals p "
            f"where business_id = '{salon.id}' and kind = 'configuration' "
            "order by created_at, id"
        )
    ]


def shown(entry: Json) -> Json:
    """What the owner chose: the entry without the columns the server makes."""
    return {k: v for k, v in entry.items() if k not in ("source", "updated_at")}


# --- saving and reading ---------------------------------------------------------------


async def test_a_configuration_is_created_replaced_read_back_and_audited(
    salon: Salon,
) -> None:
    assert (await salon.brain())["configuration"] is None  # no row: the defaults
    made = (await salon.call("PUT", "/brain/configuration", CHOSEN, ok=200)).json()
    assert shown(made) == CHOSEN and made["source"] == "owner"
    assert (await salon.brain())["configuration"] == made
    # The same again changes nothing: no row touched, no event, no `proposals` row.
    before = salon.rows(TABLE)
    assert (
        await salon.call("PUT", "/brain/configuration", CHOSEN, ok=200)
    ).json() == made
    assert salon.rows(TABLE) == before and len(proposal_rows(salon)) == 1
    # PUT replaces: what is left out goes back to the default, never stays.
    back = (await salon.call("PUT", "/brain/configuration", {}, ok=200)).json()
    assert shown(back) == DEFAULTS
    assert (await salon.brain())["configuration"] == back
    assert salon.events() == [
        ("brain_entry.created", {"kind": "configuration"}),
        (
            "brain_entry.updated",
            {
                "kind": "configuration",
                "changed": 6,
                "fields": (
                    "handoff+capture_lead+book+upselling+outside_hours+handoff_rules"
                ),
            },
        ),
    ]
    # Codes and field names only: nothing of the rules' words is in the audit.
    assert "booking_failed" not in json.dumps(salon.events())


async def test_a_save_is_one_change_with_its_proposals_row_and_an_undo(
    salon: Salon,
) -> None:
    first = (await salon.call("PUT", "/brain/configuration", CHOSEN, ok=200)).json()
    second = (
        await salon.call("PUT", "/brain/configuration", {"book": True}, ok=200)
    ).json()
    rows = proposal_rows(salon)
    assert [(r["kind"], r["source"], r["status"], r["entry_id"]) for r in rows] == [
        ("configuration", "owner", "approved", None)
    ] * 2
    assert rows[0]["before"] is None and rows[0]["after"]["book"] is True
    assert rows[1]["before"] == rows[0]["after"]
    assert rows[0]["change_id"] != rows[1]["change_id"]
    # What the screen reads to offer the undo: the newest change of this kind.
    changes = (await salon.call("GET", "/proposals", ok=200)).json()["changes"]
    # The older save is not undoable while the newer one stands on it.
    assert [(c["kind"], c["undoable"]) for c in changes] == [
        ("configuration", True),
        ("configuration", False),
    ]
    assert changes[0]["change_id"] == rows[1]["change_id"]
    # Only the newest can be undone first; undoing it puts the earlier values back.
    assert refused(
        await salon.call("POST", f"/brain/changes/{rows[0]['change_id']}/undo")
    )[:2] == (409, "undo_refused")
    await salon.call("POST", f"/brain/changes/{rows[1]['change_id']}/undo", ok=204)
    assert shown((await salon.brain())["configuration"]) == shown(first)
    assert second["handoff"] is True and first["handoff"] is False
    # Undoing the very first save removes the row: back to "no row", the defaults.
    await salon.call("POST", f"/brain/changes/{rows[0]['change_id']}/undo", ok=204)
    assert (await salon.brain())["configuration"] is None
    assert salon.target.sql(
        f"select count(*) from public.{TABLE} where business_id = '{salon.id}'"
    ) == ["0"]
    assert [e[0] for e in salon.events()].count("brain_change.undone") == 2


async def test_a_configuration_is_not_a_suggestion_in_the_api(salon: Salon) -> None:
    """Nothing approves an edited configuration: no route, so no suggestion path."""
    paths = create_app(salon.target.settings).openapi()["paths"]
    assert not [p for p in paths if p.endswith("/approve/configuration")]
    assert "/v1/businesses/{business_id}/brain/configuration" in paths
    # The other seven kinds still have theirs.
    assert len([p for p in paths if "/approve/" in p]) == 7


# --- what the API refuses -------------------------------------------------------------


def rule(condition: str, action: str = "hand_off") -> Json:
    return {"condition": condition, "action": action}


REFUSED: dict[str, tuple[Json, list[Any]]] = {
    "take_message_off": ({"take_message": False}, ["body", "take_message"]),
    "an_unknown_condition": (
        {"handoff_rules": [rule("whenever")]},
        ["body", "handoff_rules", 0, "condition"],
    ),
    "an_unknown_action": (
        {"handoff_rules": [rule("complaint", "ignore")]},
        ["body", "handoff_rules", 0, "action"],
    ),
    "an_unknown_outside_hours": (
        {"outside_hours": "closed"},
        ["body", "outside_hours"],
    ),
    "eleven_rules": (
        {"handoff_rules": [rule("complaint")] * 11},
        ["body", "handoff_rules"],
    ),
    "one_condition_twice": (
        {"handoff_rules": [rule("complaint"), rule("complaint", "take_message")]},
        ["body", "handoff_rules", 1, "condition"],
    ),
    "a_switch_that_is_text": ({"book": "yes"}, ["body", "book"]),
    "a_field_nobody_has": ({"voice": True}, ["body", "voice"]),
}


@pytest.mark.parametrize("name", list(REFUSED))
async def test_a_configuration_the_models_refuse_is_a_422_and_writes_nothing(
    salon: Salon, name: str
) -> None:
    body, place = REFUSED[name]
    before = (salon.rows(TABLE), salon.rows("proposals"), salon.events())
    status, code, details = refused(
        await salon.call("PUT", "/brain/configuration", body)
    )
    assert (status, code) == (422, "validation_error")
    assert next(loc for loc, _ in details) == place
    assert (salon.rows(TABLE), salon.rows("proposals"), salon.events()) == before


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_a_role_that_may_not_write_reads_and_cannot_save(
    http: Any, throwaway: Target, auth_users: AuthUsers, role: str
) -> None:
    salon = Salon(http, throwaway, auth_users[0], role)
    before = (salon.rows(TABLE), salon.rows("proposals"), salon.events())
    assert refused(await salon.call("PUT", "/brain/configuration", CHOSEN)) == (
        403,
        "forbidden",
        [],
    )
    assert (salon.rows(TABLE), salon.rows("proposals"), salon.events()) == before
    assert (await salon.brain())["configuration"] is None  # reading is every member's


async def test_an_administrator_saves(
    http: Any, throwaway: Target, auth_users: AuthUsers
) -> None:
    salon = Salon(http, throwaway, auth_users[0], "administrator")
    made = (await salon.call("PUT", "/brain/configuration", CHOSEN, ok=200)).json()
    assert shown(made) == CHOSEN


# --- what the table refuses ---------------------------------------------------------


def insert(business: uuid.UUID, columns: str, values: str) -> str:
    return (
        f"insert into public.{TABLE} (business_id, {columns}) "
        f"values ('{business}', {values})"
    )


def rules(*codes: str) -> str:
    """A `handoff_rules` value from `condition:action` pairs, as SQL."""
    body = ",".join(
        '{{"condition":"{}","action":"{}"}}'.format(*code.split(":")) for code in codes
    )
    return f"'[{body}]'::jsonb"


def test_the_table_takes_what_the_models_take_and_refuses_the_rest(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    owner = auth_users[0].id
    (a, b, c, d) = seed(throwaway, *[Seed(owner, f"c{i}") for i in range(4)])
    # Valid rows first: none of them is refused, each business has one row.
    accepted = {
        "defaults": insert(a, "book", "false"),
        "every_switch": insert(
            b,
            "handoff, capture_lead, book, upselling, outside_hours, handoff_rules",
            "false, true, true, true, 'message_only', "
            + rules("unknown_answer:take_message", "booking_failed:hand_off"),
        ),
        "no_rules": insert(c, "handoff_rules", "'[]'::jsonb"),
        "all_four_conditions": insert(
            d,
            "handoff_rules",
            rules(
                "asks_for_person:hand_off",
                "complaint:take_message",
                "unknown_answer:hand_off",
                "booking_failed:take_message",
            ),
        ),
    }
    assert throwaway.sqlstates(accepted) == dict.fromkeys(accepted)
    # The defaults of the table are the models' (a unit test pins the models').
    assert throwaway.sql(
        f"select take_message, handoff, capture_lead, book, upselling, outside_hours, "
        f"handoff_rules, source from public.{TABLE} where business_id = '{a}'"
    ) == [
        (
            "t|t|f|f|f|as_usual|"
            '[{"action": "hand_off", "condition": "asks_for_person"}, '
            '{"action": "hand_off", "condition": "complaint"}]|owner'
        )
    ]
    assert (
        ConfigurationData().model_dump(mode="json")["handoff_rules"]
        == DEFAULTS["handoff_rules"]
    )
    update = f"update public.{TABLE} set %s where business_id = '{a}'"
    bad: dict[str, tuple[str, str]] = {
        "take_message_off": (update % "take_message = false", CHECK),
        "take_message_null": (update % "take_message = null", NOT_NULL),
        "unknown_outside_hours": (update % "outside_hours = 'closed'", CHECK),
        "outside_hours_in_capitals": (update % "outside_hours = 'As_Usual'", CHECK),
        "source_website": (update % "source = 'website'", CHECK),
        "source_interview": (update % "source = 'interview'", CHECK),
        "a_switch_null": (update % "book = null", NOT_NULL),
        "rules_null": (update % "handoff_rules = null", NOT_NULL),
        "rules_an_object": (
            update % """handoff_rules = '{"condition":"complaint"}'::jsonb""",
            CHECK,
        ),
        "rules_a_string": (update % "handoff_rules = '\"x\"'::jsonb", CHECK),
        "rules_an_element_that_is_a_number": (
            update % "handoff_rules = '[1]'::jsonb",
            CHECK,
        ),
        "unknown_condition": (
            update % f"handoff_rules = {rules('whenever:hand_off')}",
            CHECK,
        ),
        "unknown_action": (
            update % f"handoff_rules = {rules('complaint:ignore')}",
            CHECK,
        ),
        "a_condition_in_capitals": (
            update % f"handoff_rules = {rules('Complaint:hand_off')}",
            CHECK,
        ),
        "a_rule_without_an_action": (
            update % """handoff_rules = '[{"condition":"complaint"}]'::jsonb""",
            CHECK,
        ),
        "a_rule_without_a_condition": (
            update % """handoff_rules = '[{"action":"hand_off"}]'::jsonb""",
            CHECK,
        ),
        "a_rule_with_a_third_key": (
            update
            % (
                "handoff_rules = "
                """'[{"condition":"complaint","action":"hand_off","x":1}]'::jsonb"""
            ),
            CHECK,
        ),
        "a_condition_that_is_a_number": (
            update
            % """handoff_rules = '[{"condition":1,"action":"hand_off"}]'::jsonb""",
            CHECK,
        ),
        "one_condition_twice": (
            update
            % (
                "handoff_rules = "
                + rules("complaint:hand_off", "complaint:take_message")
            ),
            CHECK,
        ),
        "eleven_rules": (
            update % f"handoff_rules = {rules(*['complaint:hand_off'] * 11)}",
            CHECK,
        ),
        "second_row": (insert(a, "book", "true"), UNIQUE),
        "a_business_that_does_not_exist": (
            insert(uuid.uuid4(), "book", "true"),
            "23503",
        ),
    }
    found = throwaway.sqlstates({name: sql for name, (sql, _) in bad.items()})
    assert found == {name: state for name, (_, state) in bad.items()}
    # Not one of them changed the row.
    assert throwaway.sql(
        f"select book, outside_hours from public.{TABLE} where business_id = '{a}'"
    ) == ["f|as_usual"]


async def test_the_save_is_in_the_audit_with_the_callers_id(
    salon: Salon, throwaway: Target
) -> None:
    await salon.call("PUT", "/brain/configuration", CHOSEN, ok=200)
    (created,) = [
        e for e in events(throwaway, salon.id) if e[0] == "brain_entry.created"
    ]
    assert created[3] == str(salon.user.id) and created[2] == str(salon.id)
    assert salon.target.sql(
        f"select updated_by = '{salon.user.id}' from public.{TABLE} "
        f"where business_id = '{salon.id}'"
    ) == ["t"]
