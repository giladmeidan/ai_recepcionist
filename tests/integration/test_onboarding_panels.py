"""T225 criterion 2: the migration that gives a reply its answer panel
(`20261210140000_onboarding_panels.sql`), proved on a THROWAWAY database, never on the
shared stack.

Every earlier migration is applied, a few replies are written, then the new file is
applied. Old rows are untouched (both columns null). Then each check refuses its row:
an unknown kind, an extra key, a missing key, four extras, an empty or 25-character
extra, a non-string, extras on a panel that is not `multi`, a panel on an owner
message, a failed turn or a fallback reply, a bad code. Permissions are unchanged:
no new grant, no new policy."""

import json
import shutil
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed
from tests.support.throwaway_db import (
    MIGRATIONS,
    apply_migration,
    psql,
    sql_literal,
    sqlstates,
    throwaway_database,
)

DB_PREFIX = "t225m_"
NEW = "20261210140000_onboarding_panels.sql"
POLICIES = (
    "select policyname || ':' || cmd || ':' || coalesce(qual, '') || ':' || "
    "coalesce(with_check, '') from pg_policies "
    "where tablename = 'onboarding_messages' order by policyname"
)
PRIVILEGES = (
    "select p || ':' || has_table_privilege('authenticated', "
    "'public.onboarding_messages', p) || ':' || has_table_privilege('anon', "
    "'public.onboarding_messages', p) from unnest(array['SELECT', 'INSERT', "
    "'UPDATE', 'DELETE']) p"
)


@dataclass(frozen=True)
class Migrated:
    database: str
    business: uuid.UUID
    policies_before: list[str]
    privileges_before: list[str]
    next_seq: list[int]  # a counter: one cell, so each case takes its own turn


def reply(
    business: uuid.UUID, turn: int, *, columns: str = "", values: str = ""
) -> str:
    """One reply of its own turn (and seq): a text, or the columns the case adds."""
    return (
        "insert into public.onboarding_messages "
        f"(business_id, seq, turn, kind, body, asked{columns}) values "
        f"('{business}', {turn}, {turn}, 'reply', 'מה המקדמה?', "
        f"'policies.deposit'{values})"
    )


def panel(**fields: object) -> str:
    return sql_literal(json.dumps(fields, ensure_ascii=False)) + "::jsonb"


@pytest.fixture(scope="module")
def migrated(
    auth_users: AuthUsers, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Migrated]:
    """A throwaway database at the migration before this one, one business with its
    session and two old replies, then this one applied."""
    before = tmp_path_factory.mktemp("migrations_before")
    for file in sorted(MIGRATIONS.glob("*.sql")):
        if file.name < NEW:
            shutil.copy(file, before / file.name)
    with throwaway_database(
        DB_PREFIX, before, [user.id for user in auth_users]
    ) as database:
        target = Target("throwaway", database, None)  # type: ignore[arg-type]
        (business,) = seed(target, Seed(auth_users[0].id, "panels"))
        psql(
            database,
            "insert into public.onboarding_sessions "
            "(business_id, state, chapter, has_sources, started_by, updated_by) "
            f"values ('{business}', 'discovery', 'business', true, "
            f"'{auth_users[0].id}', '{auth_users[0].id}');"
            + reply(business, 1)
            + ";"
            + reply(business, 2),
        )
        policies = psql(database, POLICIES)
        privileges = psql(database, PRIVILEGES)
        apply_migration(database, (MIGRATIONS / NEW).read_text(encoding="utf-8"))
        yield Migrated(database, business, policies, privileges, [100])


def take(migrated: Migrated) -> int:
    migrated.next_seq[0] += 1
    return migrated.next_seq[0]


def run(migrated: Migrated, cases: dict[str, tuple[str, str | None]]) -> None:
    """Each case is an insert; `expected` is its SQLSTATE, None when it must work."""
    statements = {name: sql for name, (sql, _expected) in cases.items()}
    found = sqlstates(migrated.database, statements)
    assert found == {name: expected for name, (_sql, expected) in cases.items()}


def with_panel(
    migrated: Migrated, value: str, code: str | None = None
) -> tuple[str, str | None]:
    """A reply with this panel (a SQL expression) and, when given, this code."""
    turn = take(migrated)
    columns = ", panel" + (", panel_dropped" if code is not None else "")
    values = f", {value}" + (f", {sql_literal(code)}" if code is not None else "")
    return reply(migrated.business, turn, columns=columns, values=values), None


def test_old_rows_are_untouched_and_the_new_columns_are_null(
    migrated: Migrated,
) -> None:
    assert psql(
        migrated.database,
        "select seq || ':' || (panel is null) || ':' || (panel_dropped is null) "
        f"from public.onboarding_messages where business_id = '{migrated.business}' "
        "and seq in (1, 2) order by seq",
    ) == ["1:true:true", "2:true:true"]
    assert psql(
        migrated.database,
        "select data_type || ':' || is_nullable || ':' || coalesce(column_default, '') "
        "from information_schema.columns where table_name = 'onboarding_messages' "
        "and column_name in ('panel', 'panel_dropped') order by column_name",
    ) == ["jsonb:YES:", "text:YES:"]


def test_a_reply_with_a_panel_of_each_kind_and_its_extras_is_allowed(
    migrated: Migrated,
) -> None:
    cases = {
        f"ok_{kind}": with_panel(migrated, panel(kind=kind, extra_options=[]), None)
        for kind in ("choice", "choice_detail", "multi", "week", "services")
    }
    cases["ok_multi_three_extras"] = with_panel(
        migrated, panel(kind="multi", extra_options=["פייפאל", "אפל פיי", "א" * 24])
    )
    cases["ok_one_character_extra"] = with_panel(
        migrated, panel(kind="multi", extra_options=["א"])
    )
    cases["ok_a_code_beside_a_panel"] = with_panel(
        migrated, panel(kind="multi", extra_options=[]), "option_dropped"
    )
    cases["ok_a_code_with_no_panel"] = (
        reply(
            migrated.business,
            take(migrated),
            columns=", panel_dropped",
            values=", 'no_panel'",
        ),
        None,
    )
    cases["ok_the_code_malformed"] = (
        reply(
            migrated.business,
            take(migrated),
            columns=", panel_dropped",
            values=", 'malformed'",
        ),
        None,
    )
    run(migrated, cases)


def test_a_panel_that_is_not_exactly_a_kind_and_extras_is_refused(
    migrated: Migrated,
) -> None:
    bad = {
        "unknown_kind": panel(kind="dropdown", extra_options=[]),
        "upper_case_kind": panel(kind="Multi", extra_options=[]),
        "kind_not_a_string": panel(kind=3, extra_options=[]),
        "kind_null": panel(kind=None, extra_options=[]),
        "kind_missing": panel(extra_options=[]),
        "extras_missing": panel(kind="multi"),
        "extra_key": panel(kind="multi", extra_options=[], label="x"),
        "extras_null": panel(kind="multi", extra_options=None),
        "extras_not_an_array": panel(kind="multi", extra_options="ביט"),
        "four_extras": panel(kind="multi", extra_options=["א", "ב", "ג", "ד"]),
        "empty_extra": panel(kind="multi", extra_options=[""]),
        "long_extra": panel(kind="multi", extra_options=["א" * 25]),
        "number_extra": panel(kind="multi", extra_options=[5]),
        "null_extra": panel(kind="multi", extra_options=[None]),
        "object_extra": panel(kind="multi", extra_options=[{"a": 1}]),
        # a nested array is not "an array of strings" (jsonpath lax mode unwraps it)
        "nested_extra": panel(kind="multi", extra_options=[["ביט"]]),
        "nested_five": panel(kind="multi", extra_options=[["א", "ב", "ג", "ד", "ה"]]),
        "nested_long": panel(kind="multi", extra_options=[["א" * 25]]),
        "extras_on_week": panel(kind="week", extra_options=["ביט"]),
        "extras_on_choice": panel(kind="choice", extra_options=["ביט"]),
        "extras_on_services": panel(kind="services", extra_options=["ביט"]),
        "empty_object": "'{}'::jsonb",
        "an_array": "'[]'::jsonb",
        "a_string": "'\"multi\"'::jsonb",
        "json_null": "'null'::jsonb",
    }
    cases: dict[str, tuple[str, str | None]] = {
        name: (with_panel(migrated, value)[0], "23514") for name, value in bad.items()
    }
    run(migrated, cases)


def test_a_panel_and_a_code_only_on_a_reply_with_a_body(migrated: Migrated) -> None:
    ok = panel(kind="multi", extra_options=[])
    b = migrated.business

    def row(turn: int, kind: str, **columns: str) -> str:
        names = ["business_id", "seq", "turn", "kind", *columns]
        values = [f"'{b}'", str(turn), str(turn), sql_literal(kind), *columns.values()]
        return (
            f"insert into public.onboarding_messages ({', '.join(names)}) "
            f"values ({', '.join(values)})"
        )

    key = "message_key"
    cases: dict[str, tuple[str, str | None]] = {}
    for column, value in (("panel", ok), ("panel_dropped", "'no_panel'")):
        cases[f"owner_message_{column}"] = (
            row(
                take(migrated),
                "owner_message",
                body="'x'",
                **{key: "gen_random_uuid()", column: value},
            ),
            "23514",
        )
        cases[f"failed_turn_{column}"] = (
            row(
                take(migrated),
                "turn_failed",
                failure_code="'model_error'",
                **{column: value},
            ),
            "23514",
        )
        cases[f"fallback_reply_{column}"] = (
            row(take(migrated), "reply", fallback="'off_list'", **{column: value}),
            "23514",
        )
    cases["ok_fallback_reply_with_neither"] = (
        row(take(migrated), "reply", fallback="'off_list'"),
        None,
    )
    run(migrated, cases)


@pytest.mark.parametrize(
    ("code", "ok"),
    [
        ("no_panel", True),
        ("wrong_kind", True),
        ("extras_not_allowed", True),
        ("option_dropped", True),
        ("a" + "b" * 63, True),
        ("a" + "b" * 64, False),
        ("", False),
        ("Wrong", False),
        ("9_lives", False),
        ("two words", False),
        ("with-dash", False),
        ("שגיאה", False),
    ],
)
def test_the_code_is_a_short_lower_case_word(
    migrated: Migrated, code: str, ok: bool
) -> None:
    statement = with_panel(migrated, panel(kind="multi", extra_options=[]), code)
    run(migrated, {"code": (statement[0], None if ok else "23514")})


def test_no_grant_and_no_policy_changed(migrated: Migrated) -> None:
    """Still SELECT and INSERT for `authenticated` (never UPDATE or DELETE), nothing
    for `anon`, the same policies; the new columns are covered by the table grant, and
    `aibos_job` still has nothing."""
    assert psql(migrated.database, PRIVILEGES) == migrated.privileges_before
    assert migrated.privileges_before == [
        "SELECT:true:false",
        "INSERT:true:false",
        "UPDATE:false:false",
        "DELETE:false:false",
    ]
    assert psql(migrated.database, POLICIES) == migrated.policies_before
    assert psql(
        migrated.database,
        "select count(*) from information_schema.column_privileges "
        "where table_name = 'onboarding_messages' and column_name in "
        "('panel', 'panel_dropped') and grantee not in ('postgres', 'authenticated')",
    ) == ["0"]
