"""The proposals table (T201 step 1): what the database itself refuses.

THROWAWAY ONLY: a fresh database `t201_*`, never the shared one (the migration is not
applied there until the orchestrator's window). The isolation matrix and the schema
self-check (grants, policies, the key) are in `tests/tenant-isolation`; the service that
writes the table is later steps.

Every statement here runs as the business's signed-in owner (`user_session_scope`: the
role `authenticated` and the user's claims, as the API does), so row-level security and
the table's grants apply as in production. Each refusal is read back as its SQLSTATE and
the NAME of the constraint that raised it, so a check cannot pass for another's reason.
Every rule is tried twice, as a direct INSERT and as a direct UPDATE of a valid row.
"""

import json
import shutil
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.core.settings import load_settings
from aibos_api.modules.brain import service as brain_service
from aibos_api.modules.brain.models import OWNER_ONLY, EntryKind
from aibos_api.modules.identity.service import UserContext, user_session_scope
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_brain import BRAIN_TABLES, REQUIRED, model_limits, row
from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    settings_for,
)
from tests.support.throwaway_db import (
    MIGRATIONS,
    apply_migration,
    throwaway_database,
)

pytestmark = pytest.mark.anyio

DB_PREFIX = "t201_"
MIGRATION = MIGRATIONS / "20261204120000_proposals.sql"
CHECK, NOT_NULL, NO_PRIVILEGE = "23514", "23502", "42501"
SOURCES = ("owner", "website", "file", "interview")
# Every kind a source other than the owner may be about; the configuration of T301 is
# the owner's alone (below: `proposals_configuration_owner_check`).
KINDS = tuple(kind.value for kind in EntryKind if kind not in OWNER_ONLY)
JSON_BOUND = 32768


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t201_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@dataclass(frozen=True)
class World:
    target: Target
    owner: uuid.UUID
    business: uuid.UUID


@pytest.fixture(scope="module")
def world(throwaway_db: str, auth_users: AuthUsers) -> Iterator[World]:
    """One business and its owner, made once as `postgres`. Every case below runs in a
    transaction that is rolled back, so nothing it writes is left for the next one."""
    target = Target(
        "throwaway", throwaway_db, settings_for(load_settings(), throwaway_db)
    )
    (business,) = seed(target, Seed(auth_users[0].id))
    try:
        yield World(target, auth_users[0].id, business)
    finally:
        target.sql("delete from public.businesses")


@pytest.fixture
async def sessions(world: World) -> AsyncIterator[SessionFactory]:
    engine = create_engine(world.target.settings)
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


class Done(Exception):
    """Raised at the end of a case so the transaction rolls back."""


@asynccontextmanager
async def signed_in(sessions: SessionFactory, user: uuid.UUID) -> AsyncIterator[Any]:
    """The business's owner, in a transaction that is always rolled back."""
    try:
        async with user_session_scope(sessions, UserContext(user_id=user)) as db:
            yield db
            raise Done
    except Done:
        pass


async def attempt(
    db: AsyncSession, sql: str, params: dict[str, Any]
) -> tuple[str, str | None] | None:
    """Run one statement in a savepoint that is always rolled back. None: it worked.
    Else the SQLSTATE and the name of the constraint (the column, for a NOT NULL)."""
    nested = await db.begin_nested()
    try:
        await db.execute(text(sql), params)
    except DBAPIError as exc:
        orig = cast(Any, exc.orig)
        return orig.sqlstate, orig.diag.constraint_name or orig.diag.column_name
    finally:
        await nested.rollback()
    return None


# --- building statements -------------------------------------------------------------


class Sql(str):
    """A value that is SQL, not a parameter."""


NOW = Sql("now()")
NEWID = Sql("gen_random_uuid()")
JSON_NULL = Sql("'null'::jsonb")  # the JSON value null, which is not SQL NULL
JSON_COLUMNS = ("suggested", "before", "after")
CASTS = {
    "id": "uuid",
    "business_id": "uuid",
    "entry_id": "uuid",
    "change_id": "uuid",
    "created_by": "uuid",
    "decided_by": "uuid",
    "decided_at": "timestamptz",
    "created_at": "timestamptz",
    "source_date": "date",
}


def fragment(column: str, value: Any, params: dict[str, Any]) -> str:
    if value is None:
        return "null"
    if isinstance(value, Sql):
        return str(value)
    if column in JSON_COLUMNS:
        params[column] = json.dumps(value)
        return f"cast(:{column} as jsonb)"
    params[column] = value
    return f"cast(:{column} as {CASTS[column]})" if column in CASTS else f":{column}"


def insert(columns: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    params: dict[str, Any] = {}
    values = [fragment(c, v, params) for c, v in columns.items()]
    names = ", ".join(columns)
    sql = f"insert into public.proposals ({names}) values ({', '.join(values)})"
    return sql, params


def update(
    business: uuid.UUID, row_id: uuid.UUID, changes: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    params: dict[str, Any] = {"_business": business, "_id": row_id}
    sets = [f"{c} = {fragment(c, v, params)}" for c, v in changes.items()]
    sql = (
        f"update public.proposals set {', '.join(sets)} "
        "where business_id = :_business and id = :_id"
    )
    return sql, params


ENTRY_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")
ENTRY = {
    "id": str(ENTRY_ID),
    "name": "Cut",
    "price_kind": "fixed",
    "price_amount": "120.00",
    "source": "owner",
    "updated_at": "2026-12-04T10:00:00+00:00",
}


def bases(me: uuid.UUID, business: uuid.UUID) -> dict[str, dict[str, Any]]:
    """Three valid rows: the owner's save, an open suggestion and an approved one. An
    applied row has the id of its row (a `service` here)."""
    suggestion = {
        "business_id": business,
        "kind": "service",
        "status": "proposed",
        "source": "website",
        "suggested": {"name": "Cut", "price_kind": "fixed", "price_amount": 120},
    }
    return {
        "owner": {
            "business_id": business,
            "kind": "service",
            "entry_id": ENTRY_ID,
            "status": "approved",
            "source": "owner",
            "change_id": NEWID,
            "decided_by": me,
            "decided_at": NOW,
            "after": ENTRY,
        },
        "suggestion": suggestion,
        "approved": {
            **suggestion,
            "entry_id": ENTRY_ID,
            "status": "approved",
            "decided_by": me,
            "decided_at": NOW,
            "after": ENTRY,
        },
    }


# --- what the checks refuse ----------------------------------------------------------


@dataclass(frozen=True)
class Refused:
    """A valid `base` row with `change` applied, and the check that must refuse it (a
    column name for a NOT NULL). Exactly one rule is broken in each, so the name is the
    only one that can raise."""

    base: str
    change: dict[str, Any]
    by: str
    state: str = CHECK


TOO_BIG = {"x": "y" * (JSON_BOUND - 9 + 1)}  # one byte over the bound
# The bound is in BYTES: these are under it in characters and over it in bytes (Hebrew
# is two bytes a letter, an emoji four), so a check counting characters lets them in.
TOO_BIG_HEBREW = {"x": "שלום" * 4100}  # 16,400 characters, about 32,800 bytes
TOO_BIG_EMOJI = {"x": "😀" * 8200}  # 8,200 characters, 32,800 bytes
JSON_VALUES: dict[str, Any] = {
    "an_array": [],
    "an_empty_object": {},
    "a_string": "x",
    "a_number": 5,
    "json_null": JSON_NULL,
    "too_big": TOO_BIG,
    "too_big_in_hebrew": TOO_BIG_HEBREW,
    "too_big_in_emoji": TOO_BIG_EMOJI,
}


def refusals(me: uuid.UUID) -> dict[str, Refused]:
    cases: dict[str, Refused] = {}

    def add(name: str, base: str, change: dict[str, Any], by: str, **kw: Any) -> None:
        cases[name] = Refused(base, change, by, **kw)

    for column, base in (
        ("kind", "suggestion"),
        ("status", "suggestion"),
        ("source", "suggestion"),
    ):
        add(f"{column}_null", base, {column: None}, column, state=NOT_NULL)
    for value in ("dog", "Service", "", "services"):
        add(
            f"kind_{value or 'empty'}",
            "suggestion",
            {"kind": value},
            "proposals_kind_check",
        )
    # (Another status than `proposed` is decided, so it carries its time: the status
    # check is then the only one broken.)
    for value in ("deleted", "Proposed", "", "pending"):
        add(
            f"status_{value or 'empty'}",
            "suggestion",
            {"status": value, "decided_at": NOW},
            "proposals_status_check",
        )
    for value in ("model", "Owner", "", "extracted"):
        add(
            f"source_{value or 'empty'}",
            "suggestion",
            {"source": value},
            "proposals_source_check",
        )
    for value in ("certain", "HIGH", "", "low"):
        add(
            f"confidence_{value or 'empty'}",
            "suggestion",
            {"confidence": value},
            "proposals_confidence_check",
        )

    # 7c. The owner is only approved or undone.
    undecided = {"status": "proposed", "decided_by": None, "decided_at": None}
    for status, extra in (
        ("rejected", {}),
        ("superseded", {}),
        ("proposed", undecided),
    ):
        add(
            f"owner_cannot_be_{status}",
            "owner",
            {"status": status, "after": None, **extra},
            "proposals_owner_status_check",
        )
    # Any other source is never undone (and it holds as much with a decider and a time).
    add(
        "website_cannot_be_undone",
        "approved",
        {"status": "undone"},
        "proposals_undone_owner_check",
    )
    add(
        "a_suggestion_cannot_be_undone",
        "suggestion",
        {
            "status": "undone",
            "decided_by": me,
            "decided_at": NOW,
            "after": ENTRY,
            "entry_id": ENTRY_ID,
        },
        "proposals_undone_owner_check",
    )
    # Any other source always has `suggested`; an owner's change never has one.
    add(
        "website_without_suggested",
        "suggestion",
        {"suggested": None},
        "proposals_owner_suggested_check",
    )
    add(
        "owner_with_suggested",
        "owner",
        {"suggested": {"name": "Cut"}},
        "proposals_owner_suggested_check",
    )
    # `approved` needs a person. NULL is the way round it that must not work.
    add(
        "owner_approved_without_decider",
        "owner",
        {"decided_by": None},
        "proposals_approved_decider_check",
    )
    add(
        "website_approved_without_decider",
        "approved",
        {"decided_by": None},
        "proposals_approved_decider_check",
    )
    # The change id: on an owner's row and always there.
    add(
        "owner_without_change_id",
        "owner",
        {"change_id": None},
        "proposals_change_check",
    )
    add(
        "suggestion_with_change_id",
        "suggestion",
        {"change_id": NEWID},
        "proposals_change_check",
    )

    # Who and when.
    add(
        "proposed_with_a_time",
        "suggestion",
        {"decided_at": NOW},
        "proposals_decided_check",
    )
    add(
        "approved_without_a_time",
        "approved",
        {"decided_at": None},
        "proposals_decided_check",
    )
    add(
        "owner_without_a_time", "owner", {"decided_at": None}, "proposals_decided_check"
    )
    add(
        "proposed_with_a_decider",
        "suggestion",
        {"decided_by": me},
        "proposals_proposed_decider_check",
    )
    add(
        "rejected_without_a_decider",
        "suggestion",
        {"status": "rejected", "decided_at": NOW},
        "proposals_decider_check",
    )
    add(
        "undone_without_a_decider",
        "owner",
        {"status": "undone", "decided_by": None},
        "proposals_decider_check",
    )

    # Before and after: nothing is applied until it is approved.
    entry = {"after": ENTRY}
    add("proposed_with_after", "suggestion", entry, "proposals_applied_check")
    add(
        "proposed_with_before",
        "suggestion",
        {"before": ENTRY},
        "proposals_applied_check",
    )
    add(
        "rejected_with_before",
        "suggestion",
        {"status": "rejected", "decided_by": me, "decided_at": NOW, "before": ENTRY},
        "proposals_applied_check",
    )
    # Every status that applies nothing, with each of the two columns.
    for status in ("rejected", "superseded"):
        decided = {"status": status, "decided_by": me, "decided_at": NOW}
        for column in ("before", "after"):
            add(
                f"{status}_with_{column}",
                "suggestion",
                {**decided, column: ENTRY},
                "proposals_applied_check",
            )
    # What an applied row holds: an owner's row has `before` or `after`, an approved
    # suggestion has `after` (approving never deletes a row).
    add(
        "owner_approved_with_neither",
        "owner",
        {"before": None, "after": None},
        "proposals_applied_shape_check",
    )
    add(
        "owner_undone_with_neither",
        "owner",
        {"status": "undone", "after": None},
        "proposals_applied_shape_check",
    )
    add(
        "approved_suggestion_without_after",
        "approved",
        {"after": None},
        "proposals_applied_shape_check",
    )
    add(
        "approved_suggestion_with_before_only",
        "approved",
        {"before": ENTRY, "after": None},
        "proposals_applied_shape_check",
    )
    # The row it was applied to: a kind with ids has one, the one-row kinds none.
    for base in ("owner", "approved"):
        add(
            f"{base}_without_entry_id",
            base,
            {"entry_id": None},
            "proposals_entry_check",
        )
        add(
            f"{base}_one_row_kind_with_entry_id",
            base,
            {"kind": "preferences"},
            "proposals_entry_check",
        )
    # T301: the receptionist's configuration is never a suggestion, from any source, and
    # it is a one-row kind like the preferences.
    for source in SOURCES[1:]:
        add(
            f"{source}_configuration",
            "suggestion",
            {"kind": "configuration", "source": source},
            "proposals_configuration_owner_check",
        )
    add(
        "owner_configuration_with_entry_id",
        "owner",
        {"kind": "configuration"},
        "proposals_entry_check",
    )
    add(
        "owner_undone_without_entry_id",
        "owner",
        {"status": "undone", "entry_id": None},
        "proposals_entry_check",
    )
    add(
        "owner_undone_location_with_entry_id",
        "owner",
        {"status": "undone", "kind": "location"},
        "proposals_entry_check",
    )

    # Times are real: `infinity` cannot be read back.
    for value in ("infinity", "-infinity"):
        stamp = Sql(f"'{value}'::timestamptz")
        add(
            f"created_at_{value}",
            "suggestion",
            {"created_at": stamp},
            "proposals_created_at_check",
        )
        add(
            f"decided_at_{value}",
            "approved",
            {"decided_at": stamp},
            "proposals_decided_at_check",
        )

    # A date and its kind.
    add(
        "date_without_kind",
        "suggestion",
        {"source_date": "2026-12-04"},
        "proposals_source_date_pair_check",
    )
    add(
        "kind_without_date",
        "suggestion",
        {"source_date_kind": "read"},
        "proposals_source_date_pair_check",
    )
    add(
        "unknown_date_kind",
        "suggestion",
        {"source_date": "2026-12-04", "source_date_kind": "crawl"},
        "proposals_source_date_kind_check",
    )
    for label, value in (
        ("early", "1999-12-31"),
        ("late", "2101-01-01"),
        ("infinity", "infinity"),
    ):
        add(
            f"date_{label}",
            "suggestion",
            {"source_date": value, "source_date_kind": "document"},
            "proposals_source_date_check",
        )

    # The JSON columns: objects, and bounded on the stored data.
    for label, value in JSON_VALUES.items():
        add(
            f"suggested_{label}",
            "suggestion",
            {"suggested": value},
            "proposals_suggested_json_check",
        )
        add(
            f"before_{label}", "owner", {"before": value}, "proposals_before_json_check"
        )
        add(f"after_{label}", "owner", {"after": value}, "proposals_after_json_check")

    # Text: trimmed, not blank, one line where it is a line, and bounded.
    for column, limit, multiline in (
        ("match_key", 600, False),
        ("source_name", 300, False),
        ("source_place", 2000, False),
        ("quote", 2000, True),
    ):
        name = f"proposals_{column}_check"
        # Any whitespace at an end, not only a space: a tab, a trailing line break, and
        # (in a UTF-8 database, as here and in CI) a no-break space.
        bad = {
            "empty": "",
            "blank": "   ",
            "leading": " x",
            "trailing": "x ",
            "leading_tab": "\tx",
            "trailing_tab": "x\t",
            "trailing_line_break": "x\n",
            "leading_no_break_space": "\u00a0x",
            "trailing_no_break_space": "x\u00a0",
            "over": "x" * (limit + 1),
        }
        if not multiline:
            bad["line_break"] = "a\nb"
        for label, value in bad.items():
            add(f"{column}_{label}", "suggestion", {column: value}, name)
    return cases


def case_ids() -> list[str]:
    return list(refusals(uuid.UUID(int=0)))


@pytest.mark.parametrize("mode", ["insert", "update"])
@pytest.mark.parametrize("name", case_ids())
async def test_every_rule_refuses_a_direct_insert_and_a_direct_update(
    world: World, sessions: SessionFactory, name: str, mode: str
) -> None:
    case = refusals(world.owner)[name]
    base = {**bases(world.owner, world.business)[case.base], "id": uuid.uuid4()}
    async with signed_in(sessions, world.owner) as db:
        if mode == "insert":
            sql, params = insert({**base, **case.change})
            assert await attempt(db, sql, params) == (case.state, case.by)
            count = "select count(*) from public.proposals where id = :id"
            assert (await db.execute(text(count), {"id": base["id"]})).scalar_one() == 0
            return
        # The base row is valid, so it goes in; the change to it is what is refused, and
        # the row is the same afterwards.
        sql, params = insert(base)
        await db.execute(text(sql), params)
        hash_sql = "select md5(t::text) from public.proposals t where id = :id"
        was = (await db.execute(text(hash_sql), {"id": base["id"]})).scalar_one()
        sql, params = update(world.business, base["id"], case.change)
        assert await attempt(db, sql, params) == (case.state, case.by)
        assert (
            await db.execute(text(hash_sql), {"id": base["id"]})
        ).scalar_one() == was


# --- what is allowed -----------------------------------------------------------------


def accepted(world: World) -> dict[str, dict[str, Any]]:
    """Rows the database must take, among them what T203, T206 and T209 will write."""
    me, business = world.owner, world.business
    base = bases(me, business)
    owner, suggestion = base["owner"], base["suggestion"]
    rows: dict[str, dict[str, Any]] = {
        "owner_add": {**owner, "after": ENTRY, "before": None},
        "owner_delete": {**owner, "before": ENTRY, "after": None},
        "owner_edit": {**owner, "before": ENTRY, "after": {**ENTRY, "name": "Cut 2"}},
        "owner_undone": {**owner, "status": "undone", "before": ENTRY},
        # T203 keeps the words said on an owner's row.
        "owner_with_the_words_said": {
            **owner,
            "quote": "אני גובה 120",
            "source_name": "interview",
        },
        "owner_one_row_kind": {**owner, "kind": "preferences", "entry_id": None},
        "owner_configuration": {**owner, "kind": "configuration", "entry_id": None},
        "owner_undone_configuration": {
            **owner,
            "kind": "configuration",
            "entry_id": None,
            "status": "undone",
        },
        "owner_undone_one_row_kind": {
            **owner,
            "kind": "location",
            "entry_id": None,
            "status": "undone",
        },
        # `created_by` and `decided_by` are the caller's word, like `updated_by`: the
        # database does not tie them to the signed-in user (`audit_events` has it).
        "owner_for_another_user": {
            **owner,
            "created_by": uuid.uuid4(),
            "decided_by": uuid.uuid4(),
        },
        "approved_new_row": {**base["approved"], "before": None, "after": ENTRY},
        "approved_over_a_row": {
            **base["approved"],
            "before": ENTRY,
            "after": {**ENTRY, "name": "Cut 2"},
        },
        # Approving what the Brain already says: before and after are both the entry.
        "approved_what_the_brain_says": {
            **base["approved"],
            "before": ENTRY,
            "after": ENTRY,
        },
        "approved_one_row_kind": {
            **base["approved"],
            "kind": "preferences",
            "entry_id": None,
        },
        "rejected": {
            **suggestion,
            "status": "rejected",
            "decided_by": me,
            "decided_at": NOW,
        },
        "superseded_by_a_person": {
            **suggestion,
            "status": "superseded",
            "decided_by": me,
            "decided_at": NOW,
        },
        # T206's job has no user: it can close a suggestion, but not approve one.
        "superseded_by_a_job": {
            **suggestion,
            "status": "superseded",
            "decided_by": None,
            "decided_at": NOW,
        },
        "hint_and_dates": {
            **suggestion,
            "confidence": "check",
            "source_date": "2000-01-01",
            "source_date_kind": "document",
        },
        "last_date_and_hint": {
            **suggestion,
            "confidence": "high",
            "source_date": "2100-12-31",
            "source_date_kind": "read",
        },
        "texts_at_their_limits": {
            **suggestion,
            "match_key": "k" * 600,
            "source_name": "n" * 300,
            "source_place": "p" * 2000,
            "quote": "q" * 2000,
            "entry_id": uuid.uuid4(),
        },
        "multiline_quote": {**suggestion, "quote": "שורה אחת\nשורה שנייה"},
        "json_at_the_bound": {**suggestion, "suggested": {"x": "y" * (JSON_BOUND - 9)}},
        # The shortest legal text of every kind: one character.
        "one_character_texts": {
            **suggestion,
            "match_key": "k",
            "source_name": "n",
            "source_place": "p",
            "quote": "q",
        },
    }
    for kind in KINDS:
        for source in SOURCES[1:]:
            rows[f"{source}_{kind}"] = {**suggestion, "kind": kind, "source": source}
    return rows


async def test_every_legal_row_is_taken_with_the_server_defaults(
    world: World, sessions: SessionFactory
) -> None:
    async with signed_in(sessions, world.owner) as db:
        found: dict[str, Any] = {}
        for name, columns in accepted(world).items():
            sql, params = insert(columns)
            found[name] = await attempt(db, sql, params)
        assert found == dict.fromkeys(found)
        # The id, the time and the creator are the server's, and `entry_id` is free.
        # No status is written: it is `proposed`, so a job's grant can leave it out.
        suggestion = bases(world.owner, world.business)["suggestion"]
        sql, params = insert({k: v for k, v in suggestion.items() if k != "status"})
        await db.execute(text(sql), params)
        defaults = (
            await db.execute(
                text(
                    "select id is not null, created_at is not null, created_by = :me, "
                    "entry_id is null, confidence is null, decided_at is null "
                    "from public.proposals "
                    "where business_id = :b and status = 'proposed'"
                ),
                {"me": world.owner, "b": world.business},
            )
        ).one()
        assert tuple(defaults) == (True,) * 6


async def test_the_time_of_a_row_is_when_it_was_written_not_when_the_transaction_began(
    world: World, sessions: SessionFactory
) -> None:
    """Two saves in one transaction (or one that waited for the Brain's write lock) must
    be ordered: `created_at` is the clock, not the start of the transaction."""
    owner = bases(world.owner, world.business)["owner"]
    async with signed_in(sessions, world.owner) as db:
        for _ in range(2):
            sql, params = insert({**owner, "id": uuid.uuid4()})
            await db.execute(text(sql), params)
        stamps = (
            await db.execute(
                text(
                    "select count(distinct created_at), "
                    "min(created_at) > transaction_timestamp() "
                    "from public.proposals where business_id = :b"
                ),
                {"b": world.business},
            )
        ).one()
        assert tuple(stamps) == (2, True)


async def test_the_later_tasks_can_move_a_row_on(
    world: World, sessions: SessionFactory
) -> None:
    """The updates T201 (approve, undo), T209 (point at a similar name, supersede) and a
    job's own supersede make: none of them is refused."""
    me = world.owner
    steps: dict[str, dict[str, Any]] = {
        "T209 points it at another entry and name": {
            "entry_id": uuid.uuid4(),
            "match_key": "Haircut",
        },
        "a person approves it": {
            "status": "approved",
            "decided_by": me,
            "decided_at": NOW,
            "before": None,
            "after": ENTRY,
        },
        "an edited approval changes what was applied": {
            "after": {**ENTRY, "name": "Cut 2"},
        },
        "the check moves, a source is read again": {
            "source_date": "2026-12-04",
            "source_date_kind": "read",
            "confidence": "check",
        },
    }
    suggestion = {
        **bases(world.owner, world.business)["suggestion"],
        "id": uuid.uuid4(),
    }
    async with signed_in(sessions, world.owner) as db:
        sql, params = insert(suggestion)
        await db.execute(text(sql), params)
        for label, changes in steps.items():
            sql, params = update(world.business, suggestion["id"], changes)
            assert await attempt(db, sql, params) is None, label
            await db.execute(text(sql), params)
        # An open one is closed by a job (no user) or by a person.
        other = {**suggestion, "id": uuid.uuid4()}
        sql, params = insert(other)
        await db.execute(text(sql), params)
        for decider in (None, me):
            sql, params = update(
                world.business,
                other["id"],
                {"status": "superseded", "decided_by": decider, "decided_at": NOW},
            )
            assert await attempt(db, sql, params) is None, decider
        # An owner's row is undone: the same row, its before and after kept.
        owner = {
            **bases(world.owner, world.business)["owner"],
            "id": uuid.uuid4(),
            "before": ENTRY,
        }
        sql, params = insert(owner)
        await db.execute(text(sql), params)
        sql, params = update(
            world.business,
            owner["id"],
            {"status": "undone", "decided_by": me, "decided_at": NOW},
        )
        assert await attempt(db, sql, params) is None


async def test_the_largest_legal_entry_of_every_kind_fits_as_suggested_before_and_after(
    world: World, sessions: SessionFactory
) -> None:
    """Every text at its limit, and every character one that JSON writes as six bytes
    (`\\u001b`, which the Brain's checks allow): the worst a legal entry can be. UTF-8
    is at most four bytes a character, a quote or a backslash two: six is the worst."""
    limits = model_limits()
    sizes: dict[str, int] = {}
    async with signed_in(sessions, world.owner) as db:
        for kind, spec in brain_service.TABLES.items():
            entry: dict[str, Any] = {
                "id": str(uuid.uuid4()),
                "source": "owner",
                "updated_at": "2026-12-04T10:00:00.123456+00:00",
            }
            for column in spec.data.model_fields:
                if (spec.table, column) in limits:
                    entry[column] = "\x1b" * limits[(spec.table, column)]
            if kind is EntryKind.PREFERENCES:
                entry["languages"] = ["he", "en", "fr", "ar", "ru", "es", "de", "it"]
            base = bases(world.owner, world.business)
            if kind is EntryKind.CONFIGURATION:
                entry["handoff_rules"] = [
                    {"condition": c, "action": "take_message"}
                    for c in ("asks_for_person", "complaint", "unknown_answer")
                ]
            one_row = kind in (
                EntryKind.LOCATION,
                EntryKind.PREFERENCES,
                EntryKind.CONFIGURATION,
            )
            owner = {
                **base["owner"],
                "kind": kind.value,
                "entry_id": None if one_row else ENTRY_ID,
                "before": entry,
                "after": entry,
            }
            suggestion = {**base["suggestion"], "kind": kind.value, "suggested": entry}
            for label, columns in (("owner", owner), ("suggestion", suggestion)):
                if label == "suggestion" and kind in OWNER_ONLY:
                    continue
                sql, params = insert(columns)
                assert await attempt(db, sql, params) is None, (kind, label)
            sizes[kind.value] = len(json.dumps(entry).encode())
    # The bound leaves room: even the largest entry is under half of it.
    assert max(sizes.values()) < JSON_BOUND // 2, sizes


# --- no delete, no other role --------------------------------------------------------


async def test_a_member_cannot_delete_a_proposal(
    world: World, sessions: SessionFactory
) -> None:
    async with signed_in(sessions, world.owner) as db:
        owner = bases(world.owner, world.business)["owner"]
        sql, params = insert({**owner, "id": uuid.uuid4()})
        await db.execute(text(sql), params)
        refused = await attempt(
            db,
            "delete from public.proposals where business_id = :b",
            {"b": world.business},
        )
        assert refused is not None and refused[0] == NO_PRIVILEGE
        # The row is still there.
        count = (
            await db.execute(
                text("select count(*) from public.proposals where business_id = :b"),
                {"b": world.business},
            )
        ).scalar_one()
        assert count == 1


# --- the seven Brain tables ----------------------------------------------------------

TABLE_COLUMNS = {
    table: ", ".join(REQUIRED[table]) + (", " if REQUIRED[table] else "") + "source"
    for table in BRAIN_TABLES
}


def brain_row(table: str, business: uuid.UUID, source: str) -> str:
    values = [*REQUIRED[table].values(), source]
    return (
        f"insert into public.{table} (business_id, {TABLE_COLUMNS[table]}) "
        f"values ('{business}', {', '.join(values)})"
    )


@pytest.mark.parametrize("mode", ["insert", "update"])
@pytest.mark.parametrize("table", BRAIN_TABLES)
async def test_each_brain_table_takes_the_four_sources_and_refuses_any_other(
    world: World, sessions: SessionFactory, table: str, mode: str
) -> None:
    wanted: dict[str, tuple[str, str | None] | None] = {}
    found: dict[str, tuple[str, str | None] | None] = {}
    values = (*SOURCES, "extracted", "model", "", "Owner", "WEBSITE", "api")
    async with signed_in(sessions, world.owner) as db:
        if mode == "update":
            await db.execute(text(brain_row(table, world.business, "'owner'")))
        for value in values:
            literal = "'" + value + "'"
            if mode == "insert":
                sql = brain_row(table, world.business, literal)
            else:
                sql = (
                    f"update public.{table} set source = {literal} "
                    f"where business_id = '{world.business}'"
                )
            found[value] = await attempt(db, sql, {})
            wanted[value] = (
                None if value in SOURCES else (CHECK, f"{table}_source_check")
            )
        # A missing source is not a way round it either.
        sql = (
            brain_row(table, world.business, "null")
            if mode == "insert"
            else (
                f"update public.{table} set source = null "
                f"where business_id = '{world.business}'"
            )
        )
        found["null"] = await attempt(db, sql, {})
        wanted["null"] = (NOT_NULL, "source")
    assert found == wanted


def test_rows_that_exist_before_the_migration_are_the_same_after_it(
    tmp_path: Path, auth_users: AuthUsers
) -> None:
    """Built from every migration but this one, with a row in each Brain table; then
    this migration is applied. The rows are the same, and `proposals` is new."""
    # Only the files before this one: a later migration may refer to `proposals`.
    earlier = tmp_path / "earlier"
    earlier.mkdir()
    for path in MIGRATIONS.glob("*.sql"):
        if path.name < MIGRATION.name:
            shutil.copy(path, earlier / path.name)
    ids = [user.id for user in auth_users]
    with throwaway_database("t201u_", earlier, ids) as name:
        target = Target("throwaway", name, settings_for(load_settings(), name))
        (business,) = seed(target, Seed(auth_users[0].id))
        for table in BRAIN_TABLES:
            columns = REQUIRED[table]
            target.sql(
                row(business, table, ", ".join(columns), ", ".join(columns.values()))
                if columns
                else f"insert into public.{table} (business_id) values ('{business}')"
            )
        fingerprint = (
            "select md5(string_agg(t::text, ',' order by t::text)) from public.{} t "
            f"where business_id = '{business}'"
        )
        before = {t: target.sql(fingerprint.format(t)) for t in BRAIN_TABLES}
        shape_before = {t: table_shape(target, t) for t in BRAIN_TABLES}
        assert target.sql("select to_regclass('public.proposals') is null") == ["t"]
        apply_migration(name, MIGRATION.read_text(encoding="utf-8"))
        after = {t: target.sql(fingerprint.format(t)) for t in BRAIN_TABLES}
        assert after == before
        assert target.sql("select to_regclass('public.proposals') is not null") == ["t"]
        # The tables themselves: columns, constraints, indexes, policies, grants. Only
        # the `source` check differs, and it now lists the four sources.
        for table in BRAIN_TABLES:
            was, now = shape_before[table], table_shape(target, table)
            four = "'owner'::text, 'website'::text, 'file'::text, 'interview'::text"
            assert [line for line in now if line not in was] == [
                f"check {table}_source_check: CHECK ((source = ANY (ARRAY[{four}])))"
            ], table
            assert [line for line in was if line not in now] == [
                f"check {table}_source_check: CHECK ((source = 'owner'::text))"
            ], table


def table_shape(target: Target, table: str) -> list[str]:
    """One line for each column, constraint, index, policy and grant of a table."""
    ident = f"'public.{table}'::regclass"
    return target.sql(
        f"""
        select 'column ' || a.attname || ' ' || format_type(a.atttypid, a.atttypmod)
          || ' ' || a.attnotnull || ' ' || coalesce(pg_get_expr(d.adbin, d.adrelid), '')
          from pg_attribute a left join pg_attrdef d
            on d.adrelid = a.attrelid and d.adnum = a.attnum
          where a.attrelid = {ident} and a.attnum > 0 and not a.attisdropped
        union all
        select 'check ' || conname || ': ' || pg_get_constraintdef(oid)
          from pg_constraint where conrelid = {ident}
        union all
        select 'index ' || indexdef from pg_indexes
          where schemaname = 'public' and tablename = '{table}'
        union all
        select 'policy ' || policyname || ' ' || cmd || ' ' || roles::text || ' '
          || coalesce(qual, '') || ' ' || coalesce(with_check, '')
          from pg_policies where schemaname = 'public' and tablename = '{table}'
        union all
        select 'acl ' || coalesce(relacl::text, '') || relrowsecurity
          || relforcerowsecurity from pg_class where oid = {ident}
        order by 1
        """
    )


def test_deleting_a_business_removes_its_proposals(
    world: World, auth_users: AuthUsers
) -> None:
    """The one legal way a proposal goes (`on delete cascade`). Another business holds
    one too, and keeps it."""
    mine, kept = seed(world.target, Seed(auth_users[0].id), Seed(auth_users[0].id))
    for business in (mine, kept):
        world.target.sql(
            "insert into public.proposals (business_id, kind, entry_id, status, "
            "source, change_id, decided_by, decided_at, after) values "
            f"('{business}', 'service', gen_random_uuid(), 'approved', 'owner', "
            f"gen_random_uuid(), '{world.owner}', now(), '{{\"name\": \"x\"}}')"
        )
    count = "select count(*) from public.proposals where business_id = '{}'"
    assert world.target.sql(count.format(mine)) == ["1"]
    world.target.sql(f"delete from public.businesses where id = '{mine}'")
    assert world.target.sql(count.format(mine)) == ["0"]
    assert world.target.sql(count.format(kept)) == ["1"]
