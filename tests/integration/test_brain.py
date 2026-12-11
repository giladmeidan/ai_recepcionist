"""The Brain tables (T101 step 1): what the database itself refuses.

THROWAWAY ONLY. The migration is not on the shared database until the merge
window (the brief: never applied by the builder), so these tests run on a fresh database
`t101_*` built from every migration (`tests/support/throwaway_db.py`) and never touch
the shared one. The isolation matrix, the policies' shape and the grants are in
`tests/tenant-isolation`. Step 2's service tests (typed errors, audit events,
roles) follow the database tests and run as the business's real users.

The statements here run as `postgres`, so only constraints can refuse them (row-level
security is the tenant-isolation suite's). Each refusal is a SQLSTATE:
23514 a check, 23505 a unique key. Nothing is written by a refused statement: the row
counts after the refusals are the counts of the valid rows before them.
"""

import json
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from decimal import Decimal
from typing import Annotated, Any, get_args, get_origin

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.core.errors import AppError
from aibos_api.modules.brain import service as brain_service
from aibos_api.modules.brain import writes as brain_writes
from aibos_api.modules.brain.models import (
    Brain,
    ConfigurationData,
    EmployeeData,
    EntryData,
    EntryKind,
    FaqData,
    HoursData,
    LocationData,
    PolicyData,
    PolicyTopic,
    PreferencesData,
    PriceKind,
    ReplyLength,
    ServiceData,
    Text,
)
from aibos_api.modules.brain.service import DuplicateEntry, read_brain
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.proposals.owner import create_entry, update_entry
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed, throwaway
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t101_"
BRAIN_TABLES = (
    "business_locations",
    "business_hours",
    "services",
    "employees",
    "policies",
    "faqs",
    "preferences",
)
# T301: the eighth, with its own rules (`test_receptionist_configuration.py`): its
# source is only `owner`, so the tests of the four sources are not about it.
CONFIGURATION_TABLE = "receptionist_configuration"
CHECK, UNIQUE = "23514", "23505"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t101_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


def counts(target: Target, business: uuid.UUID) -> dict[str, int]:
    return {
        table: int(
            target.sql(
                f"select count(*) from public.{table} where business_id = '{business}'"
            )[0]
        )
        for table in BRAIN_TABLES
    }


def row(business: uuid.UUID, table: str, columns: str, values: str) -> str:
    """One insert as `postgres`, naming the business first."""
    return (
        f"insert into public.{table} (business_id, {columns}) "
        f"values ('{business}', {values})"
    )


def hours(business: uuid.UUID, columns: str, values: str) -> str:
    return row(business, "business_hours", columns, values)


def service(business: uuid.UUID, columns: str, values: str) -> str:
    return row(business, "services", columns, values)


def change(business: uuid.UUID, table: str, assignment: str) -> str:
    """An update of the business's rows in `table`."""
    return f"update public.{table} set {assignment} where business_id = '{business}'"


def test_valid_rows_are_accepted_and_nothing_is_not_known_by_accident(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    (business,) = seed(throwaway, Seed(auth_users[0].id))
    cases = {
        # A weekly day, a day with a break, a closed day, and a dated day.
        "open_day": hours(
            business, "weekday, opens_at, closes_at", "1, '09:00', '17:00'"
        ),
        "break_day": hours(
            business,
            "weekday, opens_at, closes_at, break_starts_at, break_ends_at",
            "2, '09:00', '23:59', '13:00', '14:00'",
        ),
        # The edges of the dates the models allow, both inclusive.
        "first_date": hours(business, "on_date, is_closed", "date '2020-01-01', true"),
        "last_date": hours(business, "on_date, is_closed", "date '2100-12-31', true"),
        "closed_day": hours(business, "weekday, is_closed", "6, true"),
        "dated_day": hours(
            business, "on_date, is_closed, note", "date '2027-04-22', true, 'holiday'"
        ),
        # Every price kind, and a service whose price and duration are not known.
        "fixed": service(
            business,
            "name, price_kind, price_amount, duration_minutes",
            "'Cut', 'fixed', 120, 45",
        ),
        "from": service(
            business, "name, price_kind, price_amount", "'Colour', 'from', 250.50"
        ),
        "consultation": service(
            business, "name, price_kind", "'Bridal', 'on_consultation'"
        ),
        "unknown": service(business, "name", "'Hebrew תספורת נשים'"),
        "free": service(
            business, "name, price_kind, price_amount", "'Free look', 'fixed', 0"
        ),
        "location": row(business, "business_locations", "city", "'תל אביב'"),
        "employee": row(business, "employees", "name, notes", "'Dana', E'Sun\\nMon'"),
        "policy": row(business, "policies", "topic, statement", "'no_show', 'x'"),
        "faq": row(business, "faqs", "question, answer", "'q', 'a'"),
        "preferences": row(
            business,
            "preferences",
            "reply_length, languages",
            "'short', array['he', 'en']",
        ),
    }
    assert throwaway.sqlstates(cases) == dict.fromkeys(cases)
    # The server's defaults: an id, the source, nobody as `updated_by` (no caller here),
    # and a null price and duration stay null, never 0.
    assert throwaway.sql(
        f"select source, updated_by is null, id is not null, created_at = updated_at "
        f"from public.services where business_id = '{business}' and name = 'Bridal'"
    ) == ["owner|t|t|t"]
    assert throwaway.sql(
        f"select price_kind is null, price_amount is null, duration_minutes is null "
        f"from public.services where business_id = '{business}' and name like 'Hebrew%'"
    ) == ["t|t|t"]
    assert throwaway.sql(
        f"select languages from public.preferences where business_id = '{business}'"
    ) == ["{he,en}"]


def test_bad_data_is_refused_by_the_database_and_nothing_is_written(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    (business,) = seed(throwaway, Seed(auth_users[0].id))
    b = str(business)
    first = {
        "monday": hours(
            business, "weekday, opens_at, closes_at", "1, '09:00', '17:00'"
        ),
        "a_date": hours(business, "on_date, is_closed", "date '2027-04-22', true"),
        "cut": service(business, "name", "'Cut'"),
        "topic": row(business, "policies", "topic, statement", "'deposit', 'none'"),
        "location": row(business, "business_locations", "city", "'Haifa'"),
        "preferences": row(business, "preferences", "tone", "'warm'"),
    }
    assert throwaway.sqlstates(first) == dict.fromkeys(first)
    before = counts(throwaway, business)
    timed = "weekday, opens_at, closes_at"
    breaking = "weekday, opens_at, closes_at, break_starts_at, break_ends_at"
    bad: dict[str, tuple[str, str]] = {
        # --- hours: a day is one thing, closed or open, and its parts agree
        "day_with_neither_weekday_nor_date": (
            hours(business, "is_closed", "true"),
            CHECK,
        ),
        "day_with_both_weekday_and_date": (
            hours(
                business, "weekday, on_date, is_closed", "3, date '2027-05-01', true"
            ),
            CHECK,
        ),
        "weekday_seven": (hours(business, "weekday, is_closed", "7, true"), CHECK),
        "closed_and_open": (
            hours(
                business,
                "weekday, is_closed, opens_at, closes_at",
                "3, true, '09:00', '17:00'",
            ),
            CHECK,
        ),
        "open_without_times": (hours(business, "weekday", "3"), CHECK),
        "open_with_one_time": (
            hours(business, "weekday, opens_at", "3, '09:00'"),
            CHECK,
        ),
        "closing_before_opening": (
            hours(business, timed, "3, '17:00', '09:00'"),
            CHECK,
        ),
        "closing_at_opening": (hours(business, timed, "3, '09:00', '09:00'"), CHECK),
        "break_before_opening": (
            hours(business, breaking, "3, '09:00', '17:00', '08:00', '09:30'"),
            CHECK,
        ),
        "break_after_closing": (
            hours(business, breaking, "3, '09:00', '17:00', '16:30', '17:30'"),
            CHECK,
        ),
        "break_ending_at_closing": (
            hours(business, breaking, "3, '09:00', '17:00', '16:00', '17:00'"),
            CHECK,
        ),
        "break_backwards": (
            hours(business, breaking, "3, '09:00', '17:00', '14:00', '13:00'"),
            CHECK,
        ),
        "break_with_one_end": (
            hours(
                business,
                "weekday, opens_at, closes_at, break_starts_at",
                "3, '09:00', '17:00', '13:00'",
            ),
            CHECK,
        ),
        "break_on_a_closed_day": (
            hours(
                business,
                "weekday, is_closed, break_starts_at, break_ends_at",
                "3, true, '13:00', '14:00'",
            ),
            CHECK,
        ),
        # `time` and `date` accept 24:00 and infinity, which the driver cannot read back
        # (a row holding one would break reading the whole Brain): refused with the
        # models' limits, 23:59 and 2020-01-01 to 2100-12-31.
        "closing_at_midnight": (
            hours(business, timed, "3, '09:00', '24:00'"),
            CHECK,
        ),
        "date_infinity": (
            hours(business, "on_date, is_closed", "'infinity', true"),
            CHECK,
        ),
        "date_minus_infinity": (
            hours(business, "on_date, is_closed", "'-infinity', true"),
            CHECK,
        ),
        "date_before_2020": (
            hours(business, "on_date, is_closed", "date '2019-12-31', true"),
            CHECK,
        ),
        "date_after_2100": (
            hours(business, "on_date, is_closed", "date '2101-01-01', true"),
            CHECK,
        ),
        "second_row_for_a_weekday": (
            hours(business, timed, "1, '10:00', '12:00'"),
            UNIQUE,
        ),
        "second_row_for_a_date": (
            hours(business, "on_date, is_closed", "date '2027-04-22', true"),
            UNIQUE,
        ),
        # --- services: price kind and amount agree; no negative, no zero duration
        "fixed_without_an_amount": (
            service(business, "name, price_kind", "'A', 'fixed'"),
            CHECK,
        ),
        "from_without_an_amount": (
            service(business, "name, price_kind", "'A', 'from'"),
            CHECK,
        ),
        "amount_with_on_consultation": (
            service(
                business, "name, price_kind, price_amount", "'A', 'on_consultation', 10"
            ),
            CHECK,
        ),
        "amount_without_a_kind": (
            service(business, "name, price_amount", "'A', 10"),
            CHECK,
        ),
        "negative_price": (
            service(business, "name, price_kind, price_amount", "'A', 'fixed', -1"),
            CHECK,
        ),
        "absurd_price": (
            service(business, "name, price_kind, price_amount", "'A', 'fixed', 100001"),
            CHECK,
        ),
        "unknown_price_kind": (
            service(business, "name, price_kind", "'A', 'free'"),
            CHECK,
        ),
        "zero_duration": (service(business, "name, duration_minutes", "'A', 0"), CHECK),
        "negative_duration": (
            service(business, "name, duration_minutes", "'A', -5"),
            CHECK,
        ),
        "duration_over_a_day": (
            service(business, "name, duration_minutes", "'A', 1441"),
            CHECK,
        ),
        "second_service_with_a_name": (service(business, "name", "'Cut'"), UNIQUE),
        # --- blank, untrimmed and over-long text
        "blank_service_name": (service(business, "name", "'   '"), CHECK),
        "empty_service_name": (service(business, "name", "''"), CHECK),
        "untrimmed_service_name": (service(business, "name", "' Cut'"), CHECK),
        "service_name_over_a_line": (service(business, "name", "E'A\\nB'"), CHECK),
        "service_name_too_long": (service(business, "name", "repeat('x', 121)"), CHECK),
        "blank_description": (
            service(business, "name, description", "'A', E'\\n '"),
            CHECK,
        ),
        "blank_city": (
            change(business, "business_locations", "city = ' '"),
            CHECK,
        ),
        "blank_statement": (
            row(business, "policies", "topic, statement", "'refunds', E' \\t'"),
            CHECK,
        ),
        "blank_employee": (
            row(business, "employees", "name", "' '"),
            CHECK,
        ),
        "blank_question": (
            row(business, "faqs", "question, answer", "'', 'a'"),
            CHECK,
        ),
        "blank_answer": (
            row(business, "faqs", "question, answer", "'q', ' '"),
            CHECK,
        ),
        "blank_greeting": (
            change(business, "preferences", "greeting = '  '"),
            CHECK,
        ),
        "blank_optional_text_is_not_null": (
            change(business, "business_locations", "street = ''"),
            CHECK,
        ),
        # --- codes: a policy topic and a reply length are codes, not words
        "topic_in_capitals": (
            row(business, "policies", "topic, statement", "'Refunds', 'x'"),
            CHECK,
        ),
        "topic_with_a_space": (
            row(business, "policies", "topic, statement", "'late arrival', 'x'"),
            CHECK,
        ),
        "second_policy_for_a_topic": (
            row(business, "policies", "topic, statement", "'deposit', 'again'"),
            UNIQUE,
        ),
        "reply_length_in_capitals": (
            change(business, "preferences", "reply_length = 'Long'"),
            CHECK,
        ),
        "no_languages": (
            change(business, "preferences", "languages = '{}'"),
            CHECK,
        ),
        "a_language_that_is_not_a_code": (
            change(business, "preferences", "languages = array['he', 'English']"),
            CHECK,
        ),
        "a_null_language": (
            change(business, "preferences", "languages = array['he', null]"),
            CHECK,
        ),
        # --- the source: only the four of T201, on every table
        "source_locations": (
            change(business, "business_locations", "source = 'extracted'"),
            CHECK,
        ),
        "source_hours": (
            change(business, "business_hours", "source = 'extracted'"),
            CHECK,
        ),
        "source_services": (
            change(business, "services", "source = 'model'"),
            CHECK,
        ),
        "source_policies": (
            change(business, "policies", "source = 'crawler'"),
            CHECK,
        ),
        "source_preferences": (
            change(business, "preferences", "source = 'extracted'"),
            CHECK,
        ),
        "source_faqs": (
            row(business, "faqs", "question, answer, source", "'q', 'a', 'extracted'"),
            CHECK,
        ),
        "source_employees": (
            row(business, "employees", "name, source", "'A', 'extracted'"),
            CHECK,
        ),
        "source_null": (
            row(business, "faqs", "question, answer, source", "'q', 'a', null"),
            "23502",
        ),
        # --- the shape of a row: one location and one preferences row per business
        "second_location": (
            row(business, "business_locations", "city", "'Eilat'"),
            UNIQUE,
        ),
        "second_preferences": (
            row(business, "preferences", "tone", "'warm'"),
            UNIQUE,
        ),
        "a_business_that_does_not_exist": (
            row(uuid.uuid4(), "faqs", "question, answer", "'q', 'a'"),
            "23503",
        ),
    }
    found = throwaway.sqlstates({name: sql for name, (sql, _) in bad.items()})
    assert found == {name: state for name, (_, state) in bad.items()}
    # Not one of them wrote or changed anything: the counts are those of the valid rows.
    assert counts(throwaway, business) == before
    assert throwaway.sql(
        "select city, languages from public.business_locations l, public.preferences p "
        f"where l.business_id = '{b}' and p.business_id = '{b}'"
    ) == ["Haifa|{he}"]


# Every length limit of a Brain table, as the migration states it. A literal on purpose:
# it is the spec the database is held to, so raising a limit in the migration fails here
# (read from the catalog, the test would agree with whatever the migration says). The
# next test fails when a bounded column is missing from it.
LENGTH_LIMITS: dict[tuple[str, str], int] = {
    ("business_locations", "street"): 120,
    ("business_locations", "city"): 80,
    ("business_locations", "phone"): 32,
    ("business_locations", "email"): 254,
    ("business_locations", "website"): 300,
    ("business_locations", "arrival_notes"): 1000,
    ("business_hours", "note"): 200,
    ("services", "name"): 120,
    ("services", "description"): 1000,
    ("employees", "name"): 120,
    ("employees", "role"): 80,
    ("employees", "specialties"): 300,
    ("employees", "notes"): 500,
    ("policies", "topic"): 64,
    ("policies", "statement"): 1000,
    ("faqs", "question"): 300,
    ("faqs", "answer"): 2000,
    ("preferences", "tone"): 300,
    ("preferences", "reply_length"): 32,
    ("preferences", "greeting"): 300,
    ("preferences", "topics_to_avoid"): 1000,
    ("preferences", "handoff_rules"): 1000,
}
# The columns a minimal valid row of each table needs, as SQL values.
REQUIRED: dict[str, dict[str, str]] = {
    "business_locations": {"city": "'x'"},
    "business_hours": {"weekday": "1", "opens_at": "'09:00'", "closes_at": "'17:00'"},
    "services": {"name": "'x'"},
    "employees": {"name": "'x'"},
    "policies": {"topic": "'x'", "statement": "'x'"},
    "faqs": {"question": "'x'", "answer": "'x'"},
    "preferences": {},
}


def with_value(business: uuid.UUID, table: str, column: str, value: str) -> str:
    """A minimal valid row of `table` whose `column` is `value`."""
    columns = {**REQUIRED[table], column: value}
    return row(business, table, ", ".join(columns), ", ".join(columns.values()))


def test_every_length_limit_holds_at_the_limit_and_fails_one_over(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    # One business per column, so a unique name, topic or weekday never gets in the way.
    cases = list(LENGTH_LIMITS.items())
    businesses = seed(throwaway, *[Seed(auth_users[0].id)] * len(cases))
    statements: dict[str, str] = {}
    for business, ((table, column), limit) in zip(businesses, cases, strict=True):
        for label, length in (("at", limit), ("over", limit + 1)):
            statements[f"{table}.{column}.{label}"] = with_value(
                business, table, column, f"repeat('x', {length})"
            )
    found = throwaway.sqlstates(statements)
    assert found == {
        name: (None if name.endswith(".at") else CHECK) for name in statements
    }
    # What was kept is the rows at the limit, in full.
    for business, ((table, column), limit) in zip(businesses, cases, strict=True):
        assert throwaway.sql(
            f"select char_length({column}) from public.{table} "
            f"where business_id = '{business}'"
        ) == [str(limit)]


def database_limits(throwaway: Target) -> dict[tuple[str, str], int]:
    """Every `char_length(column) <= n` check of the Brain tables, from the catalog."""
    tables = ", ".join(f"'public.{table}'::regclass" for table in BRAIN_TABLES)
    definitions = throwaway.sql(
        "select conrelid::regclass::text || '|' || pg_get_constraintdef(oid) "
        f"from pg_constraint where contype = 'c' and conrelid = any(array[{tables}])"
    )
    return {
        (table.removeprefix("public."), column): int(limit)
        for table, definition in (line.split("|", 1) for line in definitions)
        for column, limit in re.findall(r"char_length\((\w+)\) <= (\d+)", definition)
    }


def test_every_bounded_column_is_in_the_table_of_limits(throwaway: Target) -> None:
    # The table above is complete: every `char_length(column) <= n` check of the Brain
    # tables is there with the same number, and nothing is there that the database
    # does not bound. A new bounded column fails here until it has its two cases.
    assert database_limits(throwaway) == LENGTH_LIMITS


def model_limits() -> dict[tuple[str, str], int]:
    """The length limit of every text field of the Brain's models, read from the models
    themselves (`Text.limit`), never copied."""

    def metadata(annotation: Any) -> Iterator[Any]:
        if get_origin(annotation) is Annotated:
            yield from annotation.__metadata__
        for part in get_args(annotation):
            yield from metadata(part)

    found: dict[tuple[str, str], int] = {}
    for spec in brain_service.TABLES.values():
        for name, field in spec.data.model_fields.items():
            for item in (*field.metadata, *metadata(field.annotation)):
                if isinstance(item, Text):
                    found[(spec.table, name)] = item.limit
    return found


def test_every_length_limit_of_the_models_is_the_databases(throwaway: Target) -> None:
    """The model refuses before the database does, so a limit that differs is a lie
    either way: a model that allows more than the column holds fails at the database
    with a raw error; one that allows less refuses what the database would keep. Both
    sides are read, not copied: the models' `Text.limit` and the catalog's checks."""
    modelled, bounded = model_limits(), database_limits(throwaway)
    # The two bounded columns that are no free text: their values are a fixed list.
    lists: dict[tuple[str, str], list[str]] = {
        ("policies", "topic"): [t.value for t in PolicyTopic],
        ("preferences", "reply_length"): [r.value for r in ReplyLength],
    }
    assert set(bounded) - set(modelled) == set(lists)
    assert set(modelled) <= set(bounded)
    assert modelled == {k: bounded[k] for k in modelled}
    for key, values in lists.items():
        assert max(map(len, values)) <= bounded[key], key


def test_the_numbers_and_lists_with_a_limit_hold_at_it_and_fail_one_over(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    cases = {
        # (column, value) -> the answer. A price of 100,000 shekels, a day, 8 languages.
        "price_at": (("price_kind, price_amount", "'fixed', 100000"), None),
        "price_over": (("price_kind, price_amount", "'fixed', 100000.01"), CHECK),
        "duration_at": (("duration_minutes", "1440"), None),
        "duration_over": (("duration_minutes", "1441"), CHECK),
        "duration_first": (("duration_minutes", "1"), None),
        "duration_below": (("duration_minutes", "0"), CHECK),
    }
    (business,) = seed(throwaway, Seed(auth_users[0].id))
    statements = {
        name: service(business, f"name, {columns}", f"'{name}', {values}")
        for name, ((columns, values), _) in cases.items()
    }
    # Up to 8 languages, each a two-letter code.
    expected = {name: state for name, (_, state) in cases.items()}
    for name, count, state in (("languages_at", 8, None), ("languages_over", 9, CHECK)):
        (other,) = seed(throwaway, Seed(auth_users[0].id))
        codes = ", ".join(f"'{chr(97 + n)}{chr(97 + n)}'" for n in range(count))
        statements[name] = row(other, "preferences", "languages", f"array[{codes}]")
        expected[name] = state
    assert throwaway.sqlstates(statements) == expected


def test_the_same_name_topic_weekday_or_date_in_another_business_is_allowed(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    """Every unique key starts with `business_id`: two businesses may both have a
    service called 'Cut', a policy for 'deposit', a Monday, a holiday, a location and
    preferences. (A key on the name alone would pass every other test, which seeds one
    business, and the second salon could never add 'Cut'.) The same business still may
    not: the refusals are in the bad-data test."""
    first, second = seed(throwaway, Seed(auth_users[0].id), Seed(auth_users[1].id))
    statements: dict[str, str] = {}
    for label, business in (("first", first), ("second", second)):
        statements |= {
            f"{label}_service": service(business, "name", "'Cut'"),
            f"{label}_policy": row(
                business, "policies", "topic, statement", "'deposit', 'none'"
            ),
            f"{label}_monday": hours(
                business, "weekday, opens_at, closes_at", "1, '09:00', '17:00'"
            ),
            f"{label}_holiday": hours(
                business, "on_date, is_closed", "date '2027-04-22', true"
            ),
            f"{label}_location": row(business, "business_locations", "city", "'Haifa'"),
            f"{label}_preferences": row(business, "preferences", "tone", "'warm'"),
        }
    assert throwaway.sqlstates(statements) == dict.fromkeys(statements)
    for business in (first, second):
        assert sum(counts(throwaway, business).values()) == 6


def test_deleting_a_business_deletes_its_brain(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    (business,) = seed(throwaway, Seed(auth_users[0].id))
    throwaway.sql(
        f"insert into public.services (business_id, name) values ('{business}', 'Cut');"
        f"insert into public.preferences (business_id) values ('{business}');"
        f"insert into public.policies (business_id, topic, statement) "
        f"values ('{business}', 'deposit', 'none')"
    )
    assert sum(counts(throwaway, business).values()) == 3
    throwaway.sql(f"delete from public.businesses where id = '{business}'")
    assert sum(counts(throwaway, business).values()) == 0


# --- step 2: the services, as the business's real users --------------------------

OWNER_ONLY_WRITE_ROLES = ("owner", "administrator")
READ_ONLY_ROLES = ("operator", "viewer")


@pytest.fixture
async def sessions(throwaway: Target) -> AsyncIterator[SessionFactory]:
    engine = create_engine(throwaway.settings)
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


Call = Callable[[AsyncSession], Awaitable[Any]]


def scope(sessions: SessionFactory, user: uuid.UUID) -> Any:
    return user_session_scope(sessions, UserContext(user_id=user))


def make[M: BaseModel](model: type[M], **fields: Any) -> M:
    return model.model_validate(fields)


def events(target: Target, business: uuid.UUID) -> list[tuple[str, str, str, str, Any]]:
    """The business's audit events, oldest first: action, target type, target id, actor
    and payload (parsed)."""
    rows = target.sql(
        "select action, target_type, target_id, actor_user_id, payload "
        f"from public.audit_events where business_id = '{business}' "
        "order by created_at, ctid"
    )
    out = []
    for line in rows:
        action, target_type, target_id, actor, payload = line.split("|", 4)
        out.append((action, target_type, target_id, actor, json.loads(payload)))
    return out


def sample() -> list[EntryData]:
    """One valid entry of every kind; Hebrew where a customer would read it."""
    return [
        make(LocationData, city="תל אביב", street="הרצל 1", phone="03-5551234"),
        make(
            HoursData,
            weekday=1,
            opens_at="09:00",
            closes_at="23:59",
            break_starts_at="13:00",
            break_ends_at="14:00",
        ),
        make(
            ServiceData,
            name="צבע שורשים",
            price_kind="from",
            price_amount="250.50",
            duration_minutes=90,
        ),
        make(EmployeeData, name="דנה", role="מעצבת שיער", notes="א׳ עד ה׳"),
        make(PolicyData, topic="deposit", statement="אין צורך במקדמה"),
        make(FaqData, question="יש חניה?", answer="כן, ברחוב ליד."),
        make(PreferencesData, tone="חם", languages=["he", "en"], reply_length="short"),
        make(ConfigurationData, book=True, outside_hours="message_only"),
    ]


def brain_counts(target: Target, business: uuid.UUID) -> tuple[dict[str, int], int]:
    audit = int(
        target.sql(
            f"select count(*) from public.audit_events where business_id = '{business}'"
        )[0]
    )
    return counts(target, business), audit


async def test_every_kind_is_created_read_back_and_audited(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    created = []
    for data in sample():
        async with scope(sessions, owner) as session:
            created.append(await create_entry(session, business, data))
    async with scope(sessions, owner) as session:
        brain = await read_brain(session, business)
    assert brain.business_id == business
    assert brain.location is not None and brain.location.city == "תל אביב"
    assert brain.preferences is not None
    assert brain.preferences.languages == ["he", "en"]
    (hours,) = brain.hours
    (colour,) = brain.services
    # The model's values come back as they were written: the times and the exact amount.
    assert (hours.closes_at, hours.break_ends_at) == ("23:59", "14:00")
    assert (str(colour.price_amount), colour.duration_minutes) == ("250.50", 90)
    assert [e.source for e in created] == ["owner"] * 8
    # `updated_by` is the caller; the audit event has the same actor, kind and target.
    assert throwaway.sql(
        f"select count(*) from public.services where updated_by = '{owner}'"
    ) == ["1"]
    found = events(throwaway, business)
    assert [(e[0], e[1], e[4]) for e in found] == [
        ("brain_entry.created", "brain_entry", {"kind": kind.value})
        for kind in EntryKind
    ]
    assert {e[3] for e in found} == {str(owner)}
    assert [e[2] for e in found] == [
        str(getattr(entry, "id", business)) for entry in created
    ]


async def test_pasted_text_is_cleaned_before_it_is_stored(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    """Invisible marks and Windows line ends of a paste never reach the table (review
    E2), through the real service and the real constraints."""
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    data = make(
        ServiceData,
        name="\u200fצבע\u200d שורשים\u200e",
        description="שורה א\r\nשורה ב\u2028שורה ג\ufeff",
    )
    async with scope(sessions, owner) as session:
        await create_entry(session, business, data)
    assert throwaway.sql(
        "select name, replace(description, chr(10), '/') from public.services "
        f"where business_id = '{business}'"
    ) == ["צבע שורשים|שורה א/שורה ב/שורה ג"]
    # Text that is nothing once cleaned is a refusal before any SQL, and writes nothing.
    before = brain_counts(throwaway, business)
    for bad in ("\u200b", "\u200f\u200e", "a\x1bb", "\u2028"):
        with pytest.raises(ValidationError):
            make(ServiceData, name=bad)
    assert brain_counts(throwaway, business) == before


async def test_a_row_that_was_legal_before_the_text_rules_still_reads(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    """The database allows an ESC, a tab in a name, a line separator and a name of one
    invisible mark. A row like that, written before the rules or by raw SQL, must not
    break reading the Brain (so publishing and T102's screen). Raw SQL here, because the
    models would refuse to write them."""
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    throwaway.sql(
        "insert into public.services (business_id, name, description) values "
        f"('{business}', 'a' || chr(27) || 'b', 'x' || chr(8232) || 'y'), "
        f"('{business}', chr(8203), null), "
        f"('{business}', 'c' || chr(9) || 'd', null)"
    )
    async with scope(sessions, owner) as session:
        brain = await read_brain(session, business)
    assert sorted(s.name for s in brain.services) == sorted(
        ["a\x1bb", "\u200b", "c\td"]
    )
    odd = next(s for s in brain.services if s.name == "a\x1bb")
    assert odd.description == "x\u2028y"
    # And the owner can replace it with something the rules accept.
    async with scope(sessions, owner) as session:
        await update_entry(session, business, make(ServiceData, name="צבע"), odd.id)
    async with scope(sessions, owner) as session:
        assert "צבע" in [s.name for s in (await read_brain(session, business)).services]


async def test_an_update_replaces_the_fields_and_records_who_and_what_changed(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner, other = auth_users[0].id, auth_users[1].id
    (business,) = seed(throwaway, Seed(owner))
    throwaway.sql(
        "insert into public.business_members (business_id, user_id, role) "
        f"values ('{business}', '{other}', 'administrator')"
    )
    cut = make(
        ServiceData,
        name="Cut",
        description="Wash and cut",
        price_kind="fixed",
        price_amount=120,
        duration_minutes=45,
    )
    async with scope(sessions, owner) as session:
        entry = await create_entry(session, business, cut)
    entry_id = entry.id  # type: ignore[union-attr]
    created_at = throwaway.sql(
        f"select created_at, updated_at from public.services where id = '{entry_id}'"
    )
    # An administrator changes it, in a later transaction. A field the model leaves out
    # becomes "not known" (null): the update replaces, it does not merge.
    newer = make(ServiceData, name="Cut", price_kind="from", price_amount="150.00")
    async with scope(sessions, other) as session:
        changed = await update_entry(session, business, newer, entry_id)
    assert (changed.price_kind, str(changed.price_amount)) == ("from", "150.00")  # type: ignore[union-attr]
    assert (changed.duration_minutes, changed.description) == (None, None)  # type: ignore[union-attr]
    assert throwaway.sql(
        "select updated_by, updated_at > created_at, duration_minutes is null "
        f"from public.services where id = '{entry_id}'"
    ) == [f"{other}|t|t"]
    assert created_at[0].split("|")[0] == created_at[0].split("|")[1]
    found = events(throwaway, business)
    assert [e[0] for e in found] == ["brain_entry.created", "brain_entry.updated"]
    assert found[1][2:4] == (str(entry_id), str(other))
    assert found[1][4] == {
        "kind": "service",
        "changed": 4,
        "fields": "description+price_kind+price_amount+duration_minutes",
    }
    # The same values again change nothing: no row touched, no event.
    stamp = throwaway.sql(
        f"select updated_at from public.services where id = '{entry_id}'"
    )
    async with scope(sessions, owner) as session:
        again = await update_entry(session, business, newer, entry_id)
    assert again == changed
    assert (
        throwaway.sql(f"select updated_at from public.services where id = '{entry_id}'")
        == stamp
    )
    assert len(events(throwaway, business)) == 2
    # The one-row kinds are updated without an id.
    async with scope(sessions, owner) as session:
        await create_entry(session, business, make(LocationData, city="Haifa"))
    async with scope(sessions, owner) as session:
        await update_entry(session, business, make(LocationData, city="Eilat"))
    assert events(throwaway, business)[-1][4] == {
        "kind": "location",
        "changed": 1,
        "fields": "city",
    }
    # An id is required for the other five and refused for these two.
    async with scope(sessions, owner) as session:
        with pytest.raises(ValueError, match="entry_id"):
            await update_entry(session, business, cut)
        with pytest.raises(ValueError, match="entry_id"):
            await update_entry(
                session, business, make(LocationData, city="X"), entry_id
            )


async def test_updating_what_is_not_there_or_not_yours_is_not_found(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    a_user, b_user = auth_users[0].id, auth_users[1].id
    a, b = seed(throwaway, Seed(a_user, "A"), Seed(b_user, "B"))
    price = make(ServiceData, name="Cut", price_kind="fixed", price_amount=100)
    async with scope(sessions, b_user) as session:
        theirs = await create_entry(session, b, price)
    their_id = theirs.id  # type: ignore[union-attr]
    changed = make(ServiceData, name="Cut", price_kind="fixed", price_amount=1)
    before = brain_counts(throwaway, b)
    for business, entry_id, data in (
        (a, their_id, changed),  # B's row through A's own business
        (b, their_id, changed),  # B's row through B, but the caller is not a member
        (a, uuid.uuid4(), changed),  # an id that is nowhere
        (a, None, make(LocationData, city="Haifa")),  # no location yet
        (a, None, make(PreferencesData)),  # no preferences yet
    ):
        async with scope(sessions, a_user) as session:
            with pytest.raises(AppError) as refused:
                await update_entry(session, business, data, entry_id)
        assert (refused.value.code, refused.value.status_code) == ("not_found", 404)
    assert brain_counts(throwaway, b) == before
    assert throwaway.sql(
        f"select price_amount from public.services where id = '{their_id}'"
    ) == ["100.00"]
    assert len(events(throwaway, b)) == 1


async def test_a_member_of_two_businesses_cannot_reach_one_through_the_other(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    """Row-Level Security lets this user see both businesses, so only the service's own
    `business_id` filter stands between A's id and B's row (review Q7)."""
    user = auth_users[0].id
    a, b = seed(throwaway, Seed(user, "A"), Seed(user, "B"))
    async with scope(sessions, user) as session:
        theirs = await create_entry(
            session,
            b,
            make(ServiceData, name="Cut", price_kind="fixed", price_amount=1),
        )
        await create_entry(session, b, make(FaqData, question="q", answer="a"))
        await create_entry(session, a, make(ServiceData, name="Mine"))
    their_id = theirs.id  # type: ignore[union-attr]
    before = (brain_counts(throwaway, a), brain_counts(throwaway, b))
    row_before = throwaway.sql("select md5(s::text) from public.services s")
    async with scope(sessions, user) as session:
        with pytest.raises(AppError) as refused:
            await update_entry(
                session, a, make(ServiceData, name="Cut", duration_minutes=5), their_id
            )
    assert (refused.value.code, refused.value.status_code) == ("not_found", 404)
    # The control: through B's own id the same call works, so the refusal was the id.
    async with scope(sessions, user) as session:
        await update_entry(
            session, b, make(ServiceData, name="Cut", duration_minutes=5), their_id
        )
    assert throwaway.sql(
        f"select duration_minutes from public.services where id = '{their_id}'"
    ) == ["5"]
    assert (brain_counts(throwaway, a)[0], brain_counts(throwaway, b)[0]) == (
        before[0][0],
        before[1][0],
    )
    assert [e[0] for e in events(throwaway, a)] == ["brain_entry.created"]
    assert throwaway.sql("select md5(s::text) from public.services s") != row_before
    async with scope(sessions, user) as session:
        assert [s.name for s in (await read_brain(session, a)).services] == ["Mine"]


async def test_a_second_row_for_a_unique_key_is_a_typed_error_and_nothing_is_written(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    monday = make(HoursData, weekday=1, opens_at="09:00", closes_at="17:00")
    holiday = make(HoursData, on_date="2027-04-22", is_closed=True)
    cut = make(ServiceData, name="Cut")
    deposit = make(PolicyData, topic="deposit", statement="none")
    haifa = make(LocationData, city="Haifa")
    warm = make(PreferencesData, tone="warm")
    ids = {}
    for data in (monday, holiday, cut, deposit, haifa, warm):
        async with scope(sessions, owner) as session:
            ids[type(data).__name__, getattr(data, "name", None)] = await create_entry(
                session, business, data
            )
    before = brain_counts(throwaway, business)
    # All the refusals, then a good write, in ONE transaction: each refusal is rolled
    # back on its own, so the caller can carry on and its good write is kept.
    attempts: list[tuple[EntryData, EntryKind, str]] = [
        (make(HoursData, weekday=1, is_closed=True), EntryKind.HOURS, "weekday"),
        (
            make(HoursData, on_date="2027-04-22", is_closed=True),
            EntryKind.HOURS,
            "on_date",
        ),
        (
            make(ServiceData, name="Cut", price_kind="on_consultation"),
            EntryKind.SERVICE,
            "name",
        ),
        (
            make(PolicyData, topic="deposit", statement="again"),
            EntryKind.POLICY,
            "topic",
        ),
        (make(LocationData, city="Eilat"), EntryKind.LOCATION, "business"),
        (make(PreferencesData, tone="cold"), EntryKind.PREFERENCES, "business"),
    ]
    async with scope(sessions, owner) as session:
        for attempt, kind, field in attempts:
            with pytest.raises(DuplicateEntry) as refused:
                await create_entry(session, business, attempt)
            assert (refused.value.kind, refused.value.field) == (kind, field)
            assert "Cut" not in str(refused.value)
        await create_entry(session, business, make(ServiceData, name="Other"))
    after_counts, after_audit = brain_counts(throwaway, business)
    assert after_counts["services"] == before[0]["services"] + 1
    assert {k: v for k, v in after_counts.items() if k != "services"} == {
        k: v for k, v in before[0].items() if k != "services"
    }
    assert after_audit == before[1] + 1
    # An update that takes another row's key is the same error and changes nothing.
    async with scope(sessions, owner) as session:
        brain = await read_brain(session, business)
    other = next(s for s in brain.services if s.name == "Other")
    friday = make(HoursData, weekday=5, is_closed=True)
    async with scope(sessions, owner) as session:
        friday_entry = await create_entry(session, business, friday)
    before = brain_counts(throwaway, business)
    async with scope(sessions, owner) as session:
        with pytest.raises(DuplicateEntry) as renamed:
            await update_entry(
                session, business, make(ServiceData, name="Cut"), other.id
            )
        assert (renamed.value.kind, renamed.value.field) == (EntryKind.SERVICE, "name")
        with pytest.raises(DuplicateEntry) as moved:
            await update_entry(
                session,
                business,
                make(HoursData, weekday=1, is_closed=True),
                friday_entry.id,  # type: ignore[union-attr]
            )
        assert moved.value.field == "weekday"
    assert brain_counts(throwaway, business) == before
    assert throwaway.sql(
        f"select name from public.services where id = '{other.id}'"
    ) == ["Other"]


@pytest.mark.parametrize("role", [*OWNER_ONLY_WRITE_ROLES, *READ_ONLY_ROLES])
async def test_roles_owner_and_administrator_write_and_every_member_reads(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory, role: str
) -> None:
    user = auth_users[0].id
    (business,) = seed(throwaway, Seed(user, role=role))
    throwaway.sql(
        f"insert into public.services (business_id, name) values ('{business}', 'Cut')"
    )
    existing = throwaway.sql(
        f"select id from public.services where business_id = '{business}'"
    )[0]
    new = make(ServiceData, name="New")
    renamed = make(ServiceData, name="Cut", duration_minutes=30)
    before = brain_counts(throwaway, business)
    async with scope(sessions, user) as session:
        brain = await read_brain(session, business)
    assert [s.name for s in brain.services] == ["Cut"]
    if role in OWNER_ONLY_WRITE_ROLES:
        async with scope(sessions, user) as session:
            await create_entry(session, business, new)
            await update_entry(session, business, renamed, uuid.UUID(existing))
        assert brain_counts(throwaway, business)[1] == before[1] + 2
        return
    writes: list[Call] = [
        lambda s: create_entry(s, business, new),
        lambda s: update_entry(s, business, renamed, uuid.UUID(existing)),
    ]
    for call in writes:
        async with scope(sessions, user) as session:
            with pytest.raises(AppError) as refused:
                await call(session)
        assert (refused.value.code, refused.value.status_code) == ("forbidden", 403)
    assert brain_counts(throwaway, business) == before


async def test_a_non_member_gets_the_answer_for_a_business_that_does_not_exist(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner, stranger = auth_users[0].id, auth_users[1].id
    (business,) = seed(throwaway, Seed(owner))
    async with scope(sessions, owner) as session:
        entry = await create_entry(session, business, make(ServiceData, name="Cut"))
    entry_id = entry.id  # type: ignore[union-attr]
    before = brain_counts(throwaway, business)

    async def answers(target_business: uuid.UUID) -> list[tuple[str, int, str]]:
        found = []
        calls: list[Call] = [
            lambda s: read_brain(s, target_business),
            lambda s: create_entry(s, target_business, make(ServiceData, name="X")),
            lambda s: update_entry(
                s, target_business, make(ServiceData, name="Y"), entry_id
            ),
        ]
        for call in calls:
            async with scope(sessions, stranger) as session:
                with pytest.raises(AppError) as refused:
                    await call(session)
            e = refused.value
            found.append((str(e.code), e.status_code, e.message))
        return found

    real, missing = await answers(business), await answers(uuid.uuid4())
    assert real == missing
    assert {(code, status) for code, status, _ in real} == {("not_found", 404)}
    assert brain_counts(throwaway, business) == before


async def test_data_the_database_refuses_is_refused_by_the_model_and_leaves_nothing(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    # Built without validation, to reach the database through the service: the model
    # refuses each of these (`model_validate` below), and so does a check constraint.
    bad: list[EntryData] = [
        HoursData.model_construct(
            weekday=1, is_closed=False, opens_at="17:00", closes_at="09:00"
        ),
        HoursData.model_construct(weekday=2, is_closed=True, opens_at="09:00"),
        ServiceData.model_construct(name="A", price_kind=PriceKind.FIXED),
        ServiceData.model_construct(
            name="A", price_kind=PriceKind.ON_CONSULTATION, price_amount=Decimal(5)
        ),
        ServiceData.model_construct(name="A", duration_minutes=0),
        ServiceData.model_construct(name="  "),
        LocationData.model_construct(city=""),
        PreferencesData.model_construct(languages=[]),
    ]
    async with scope(sessions, owner) as session:
        good = await create_entry(session, business, make(ServiceData, name="Good"))
    before = brain_counts(throwaway, business)
    async with scope(sessions, owner) as session:
        for data in bad:
            with pytest.raises(ValidationError):
                type(data).model_validate(data.model_dump())
            with pytest.raises(IntegrityError) as refused:
                await create_entry(session, business, data)
            assert getattr(refused.value.orig, "sqlstate", None) == CHECK
        # The same on update: the row keeps its values.
        with pytest.raises(IntegrityError):
            await update_entry(
                session,
                business,
                ServiceData.model_construct(name="Good", duration_minutes=0),
                good.id,  # type: ignore[union-attr]
            )
    assert brain_counts(throwaway, business) == before
    assert throwaway.sql(
        f"select duration_minutes is null from public.services where id = '{good.id}'"  # type: ignore[union-attr]
    ) == ["t"]


async def test_a_failing_audit_write_keeps_nothing_even_if_the_caller_carries_on(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    async with scope(sessions, owner) as session:
        entry = await create_entry(
            session, business, make(ServiceData, name="Cut", duration_minutes=30)
        )
    before = brain_counts(throwaway, business)

    async def failing(*_: Any, **__: Any) -> None:
        raise RuntimeError("the audit write failed")

    monkeypatch.setattr(brain_writes, "record", failing)
    async with scope(sessions, owner) as session:
        with pytest.raises(RuntimeError, match="audit"):
            await create_entry(session, business, make(ServiceData, name="New"))
        with pytest.raises(RuntimeError, match="audit"):
            await update_entry(
                session,
                business,
                make(ServiceData, name="Cut", duration_minutes=99),
                entry.id,  # type: ignore[union-attr]
            )
    assert brain_counts(throwaway, business) == before
    assert throwaway.sql(
        f"select duration_minutes from public.services where id = '{entry.id}'"  # type: ignore[union-attr]
    ) == ["30"]


async def test_the_whole_brain_is_read_in_a_stable_order_and_only_this_business(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner, other = auth_users[0].id, auth_users[1].id
    business, elsewhere = seed(throwaway, Seed(owner, "A"), Seed(other, "B"))
    names = ["ב", "Cut", "א", "a"]
    entries: list[EntryData] = [
        make(HoursData, on_date="2027-04-22", is_closed=True),
        make(HoursData, weekday=6, is_closed=True),
        make(HoursData, on_date="2027-01-01", is_closed=True),
        make(HoursData, weekday=0, opens_at="09:00", closes_at="17:00"),
        make(HoursData, weekday=3, opens_at="09:00", closes_at="17:00"),
        *[make(ServiceData, name=n) for n in names],
        *[make(FaqData, question=q, answer="x") for q in ("ג", "ב", "א")],
        *[make(PolicyData, topic=t, statement="x") for t in ("refunds", "children")],
        *[make(EmployeeData, name=n) for n in ("Yael", "Dana")],
    ]
    async with scope(sessions, owner) as session:
        for data in entries:
            await create_entry(session, business, data)
    async with scope(sessions, other) as session:
        await create_entry(session, elsewhere, make(ServiceData, name="Not mine"))
    async with scope(sessions, owner) as session:
        first = await read_brain(session, business)
    async with scope(sessions, owner) as session:
        second = await read_brain(session, business)
    assert first == second
    assert [(h.weekday, str(h.on_date)) for h in first.hours] == [
        (0, "None"),
        (3, "None"),
        (6, "None"),
        (None, "2027-01-01"),
        (None, "2027-04-22"),
    ]
    # Byte order, not locale order: capitals, then lower case, then Hebrew.
    assert [s.name for s in first.services] == ["Cut", "a", "א", "ב"]
    assert [f.question for f in first.faqs] == ["א", "ב", "ג"]
    assert [p.topic for p in first.policies] == ["children", "refunds"]
    assert [e.name for e in first.employees] == ["Dana", "Yael"]
    assert (first.location, first.preferences) == (None, None)
    assert isinstance(first, Brain)
