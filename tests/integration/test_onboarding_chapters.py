"""T224 criterion 3: the migration that gives the setup its chapters
(`20261210120000_onboarding_chapters.sql`), proved on a THROWAWAY database, never on
the shared stack.

Every earlier migration is applied, one session is seeded per state (the two kinds of
`discovery`: with and without a turn), then the new file is applied. The backfill is
the rule of the file's header: `sources -> sources`, `discovery -> business`,
`review -> review`, `ready -> ready`, with no audit row and no change to `updated_at`
or `updated_by`. Then the checks: `chapter` is not null, one of the eight keys and
consistent with `state`, default `sources`; `passed` has `skipped`'s shape and never
overlaps it. Permissions are unchanged: no new grant, no new policy."""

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
    sqlstates,
    throwaway_database,
)

DB_PREFIX = "t224m_"
NEW = "20261210120000_onboarding_chapters.sql"


@dataclass(frozen=True)
class Sessions:
    database: str
    ids: dict[str, uuid.UUID]  # the case's name -> its business
    before: dict[str, str]  # the case's name -> its row (updated_at, updated_by) before
    audit_before: str


# case -> (state, has a turn, the chapter the backfill gives)
CASES: dict[str, tuple[str, bool, str]] = {
    "sources": ("sources", False, "sources"),
    "discovery_without_a_turn": ("discovery", False, "business"),
    "discovery_with_a_turn": ("discovery", True, "business"),
    "review": ("review", False, "review"),
    "review_with_a_turn": ("review", True, "review"),
    "ready": ("ready", False, "ready"),
}
ROW = (
    "select updated_at::text || '|' || coalesce(updated_by::text, '') "
    "from public.onboarding_sessions where business_id = '{}'"
)


def a_turn(business: uuid.UUID) -> str:
    return (
        "insert into public.onboarding_messages "
        "(business_id, seq, turn, kind, message_key, body) values "
        f"('{business}', 1, 1, 'owner_message', gen_random_uuid(), 'x');"
    )


@pytest.fixture(scope="module")
def migrated(
    auth_users: AuthUsers, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Sessions]:
    """A throwaway database at the migration before this one, a session per case, then
    this one applied."""
    before = tmp_path_factory.mktemp("migrations_before")
    for file in sorted(MIGRATIONS.glob("*.sql")):
        if file.name < NEW:
            shutil.copy(file, before / file.name)
    with throwaway_database(
        DB_PREFIX, before, [user.id for user in auth_users]
    ) as database:
        target = Target("throwaway", database, None)  # type: ignore[arg-type]
        ids = dict(
            zip(
                CASES,
                seed(target, *[Seed(auth_users[0].id, name) for name in CASES]),
                strict=True,
            )
        )
        for name, (state, turn, _chapter) in CASES.items():
            business = ids[name]
            psql(
                database,
                "insert into public.onboarding_sessions "
                "(business_id, state, has_sources, skipped, started_by, updated_by) "
                f"values ('{business}', '{state}', true, array['location.city'], "
                f"'{auth_users[0].id}', '{auth_users[0].id}');"
                + (a_turn(business) if turn else ""),
            )
        rows = {n: psql(database, ROW.format(ids[n]))[0] for n in CASES}
        audit = psql(database, "select count(*) from public.audit_events")[0]
        apply_migration(database, (MIGRATIONS / NEW).read_text(encoding="utf-8"))
        yield Sessions(database, ids, rows, audit)


def one(database: str, sql: str) -> str:
    (found,) = psql(database, sql)
    return found


def test_each_session_gets_the_chapter_its_state_gives(migrated: Sessions) -> None:
    for name, (state, _turn, chapter) in CASES.items():
        found = psql(
            migrated.database,
            "select state || '|' || chapter || '|' || passed::text "
            "from public.onboarding_sessions "
            f"where business_id = '{migrated.ids[name]}'",
        )
        assert found == [f"{state}|{chapter}|{{}}"], name


def test_the_backfill_moves_nothing_and_writes_no_audit_row(migrated: Sessions) -> None:
    for name in CASES:
        row = ROW.format(migrated.ids[name])
        assert psql(migrated.database, row) == [migrated.before[name]], name
        kept = psql(
            migrated.database,
            "select skipped::text || coalesce(has_sources::text, '') "
            "from public.onboarding_sessions "
            f"where business_id = '{migrated.ids[name]}'",
        )
        assert kept == ["{location.city}true"], name
    now = one(migrated.database, "select count(*) from public.audit_events")
    assert now == migrated.audit_before


def test_chapter_is_not_null_one_of_eight_and_consistent_with_the_state(
    migrated: Sessions,
) -> None:
    b = migrated.ids["discovery_with_a_turn"]
    update = f"update public.onboarding_sessions set {{}} where business_id = '{b}'"
    cases = {
        "null": update.format("chapter = null"),
        "unknown": update.format("chapter = 'launch'"),
        "empty": update.format("chapter = ''"),
        "discovery_as_sources": update.format("chapter = 'sources'"),
        "discovery_as_review": update.format("chapter = 'review'"),
        "discovery_as_ready": update.format("chapter = 'ready'"),
        "review_state_in_a_chapter": update.format("state = 'review'"),
        "state_apart": update.format("state = 'sources', chapter = 'hours'"),
        # the five asking chapters are all in discovery
        **{
            f"ok_{chapter}": update.format(f"chapter = '{chapter}'")
            for chapter in ("hours", "services", "policies", "later", "business")
        },
        "together": update.format("state = 'review', chapter = 'review'"),
    }
    found = sqlstates(migrated.database, cases)
    refused = {k for k in cases if not k.startswith("ok_") and k != "together"}
    assert found == {
        k: ("23502" if k == "null" else "23514") if k in refused else None
        for k in cases
    }


def test_the_default_is_sources_and_a_new_session_starts_there(
    migrated: Sessions,
) -> None:
    (default,) = psql(
        migrated.database,
        "select pg_get_expr(d.adbin, d.adrelid) from pg_attrdef d "
        "join pg_attribute a on a.attrelid = d.adrelid and a.attnum = d.adnum "
        "where d.adrelid = 'public.onboarding_sessions'::regclass "
        "and a.attname = 'chapter'",
    )
    assert default == "'sources'::text"
    other = migrated.ids["ready"]
    psql(
        migrated.database,
        f"delete from public.onboarding_sessions where business_id = '{other}'",
    )
    psql(
        migrated.database,
        f"insert into public.onboarding_sessions (business_id) values ('{other}')",
    )
    assert psql(
        migrated.database,
        "select state || '|' || chapter || '|' || passed::text "
        f"from public.onboarding_sessions where business_id = '{other}'",
    ) == ["sources|sources|{}"]


def test_passed_has_skippeds_checks_and_never_overlaps_it(migrated: Sessions) -> None:
    b = migrated.ids["review"]

    def update(passed: str, skipped: str = "array[]::text[]") -> str:
        return (
            f"update public.onboarding_sessions set passed = {passed}, "
            f"skipped = {skipped} where business_id = '{b}'"
        )

    refused_lists = {
        "empty_id": update("array['']"),
        "trailing_dot": update("array['a.']"),
        "no_group": update("array['website']"),
        "comma": update("array['a.b,c.d']"),
        "upper": update("array['Location.city']"),
        "null": update("array[null]::text[]"),
        "too_long": update(f"array['a.{'b' * 99}']"),
        "two_dimensions": update("array[array['a.b']]"),
        "too_many": update("array(select 'a.b' || g from generate_series(1, 101) g)"),
        "overlap": update("array['a.b', 'location.city']", "array['location.city']"),
        "overlap_by_one": update("array['a.b']", "array['c.d', 'a.b']"),
    }
    allowed = {
        "none": update("array[]::text[]"),
        "two": update("array['location.website', 'services.prices']"),
        "longest": update(f"array['a.{'b' * 98}']"),
        "next_to_skipped": update("array['a.b']", "array['c.d']"),
    }
    found = sqlstates(migrated.database, {**refused_lists, **allowed})
    assert found == {
        **dict.fromkeys(refused_lists, "23514"),
        **dict.fromkeys(allowed),
    }


def test_no_grant_and_no_policy_changed(migrated: Sessions) -> None:
    """Still SELECT, INSERT and UPDATE (never DELETE) for `authenticated`, nothing for
    `anon`, and the same three membership policies."""
    privileges = psql(
        migrated.database,
        "select p || ':' || has_table_privilege('authenticated', "
        "'public.onboarding_sessions', p) from unnest(array['SELECT', 'INSERT', "
        "'UPDATE', 'DELETE']) p",
    )
    assert privileges == [
        "SELECT:true",
        "INSERT:true",
        "UPDATE:true",
        "DELETE:false",
    ]
    assert psql(
        migrated.database,
        "select has_table_privilege('anon', 'public.onboarding_sessions', 'SELECT')",
    ) == ["f"]
    policies = psql(
        migrated.database,
        "select policyname || ':' || cmd from pg_policies "
        "where tablename = 'onboarding_sessions' order by policyname",
    )
    assert policies == [
        "onboarding_sessions_insert:INSERT",
        "onboarding_sessions_select:SELECT",
        "onboarding_sessions_update:UPDATE",
    ]
