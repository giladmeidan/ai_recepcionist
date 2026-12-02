"""The Brain tables (T101 step 1): what the database itself refuses.

THROWAWAY ONLY. The migration is not on the shared database until the merge
window (the brief: never applied by the builder), so these tests run on a fresh database
`t101_*` built from every migration (`tests/support/throwaway_db.py`) and never touch
the shared one. The isolation matrix, the policies' shape and the grants are in
`tests/tenant-isolation`. Step 2 adds the service tests (models, audit events, roles)
to this file.

The statements here run as `postgres`, so only constraints can refuse them (row-level
security is the tenant-isolation suite's). Each refusal is a SQLSTATE:
23514 a check, 23505 a unique key. Nothing is written by a refused statement: the row
counts after the refusals are the counts of the valid rows before them.
"""

import uuid
from collections.abc import Iterator

import pytest

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed, throwaway
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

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
            "2, '09:00', '24:00', '13:00', '14:00'",
        ),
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
        # --- the source: only the owner, today, on every table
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
            change(business, "policies", "source = 'website'"),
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
