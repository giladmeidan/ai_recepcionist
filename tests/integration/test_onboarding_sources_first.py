"""T223 criterion 5: the migration that makes the setup start with the sources step
(`20261209120000_onboarding_sources_first.sql`), proved on a THROWAWAY database, never
on the shared stack.

Every earlier migration is applied, one session is seeded per old state (and the two
kinds of `discovery`), then the new file is applied. The audit rows it writes are its
one documented exception to `record()` (see the file's header): per moved session one
`onboarding.state_moved {from, to, migration: true}`, the actor null, none for a session
that stays."""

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

DB_PREFIX = "t223m_"
NEW = "20261209120000_onboarding_sources_first.sql"


@dataclass(frozen=True)
class Sessions:
    database: str
    ids: dict[str, uuid.UUID]  # the case's name -> its business


# case -> (state before, its one onboarding_messages row, state after, moved)
CASES: dict[str, tuple[str, str | None, str, bool]] = {
    "preferences": ("preferences", None, "review", True),
    "discovery_without_a_turn": ("discovery", None, "sources", True),
    "discovery_with_a_turn": ("discovery", "owner", "discovery", False),
    "discovery_with_a_failed_turn": ("discovery", "failed", "discovery", False),
    "sources": ("sources", None, "sources", False),
    "review": ("review", None, "review", False),
    "ready": ("ready", None, "ready", False),
}


def state_default(database: str) -> list[str]:
    return psql(
        database,
        "select pg_get_expr(d.adbin, d.adrelid) from pg_attrdef d "
        "join pg_attribute a on a.attrelid = d.adrelid and a.attnum = d.adnum "
        "where d.adrelid = 'public.onboarding_sessions'::regclass "
        "and a.attname = 'state'",
    )


def message_sql(business: uuid.UUID, kind: str) -> str:
    if kind == "failed":
        return (
            "insert into public.onboarding_messages "
            "(business_id, seq, turn, kind, failure_code) "
            f"values ('{business}', 1, 1, 'turn_failed', 'model_timeout');"
        )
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
        for name, (state, turn, _after, _moved) in CASES.items():
            business = ids[name]
            has_sources = "true" if name == "discovery_with_a_turn" else "null"
            psql(
                database,
                "insert into public.onboarding_sessions "
                "(business_id, state, has_sources, skipped, started_by, updated_by) "
                f"values ('{business}', '{state}', {has_sources}, "
                f"array['location.city'], '{auth_users[0].id}', '{auth_users[0].id}');"
                + (message_sql(business, turn) if turn else ""),
            )
        # Before: the old check holds `preferences`, the old default is `discovery`.
        assert state_default(database) == ["'discovery'::text"]
        apply_migration(database, (MIGRATIONS / NEW).read_text(encoding="utf-8"))
        yield Sessions(database, ids)


def test_each_old_state_is_rewritten_or_kept_as_the_brief_says(
    migrated: Sessions,
) -> None:
    for name, (_before, _turn, after, _moved) in CASES.items():
        found = psql(
            migrated.database,
            "select state from public.onboarding_sessions "
            f"where business_id = '{migrated.ids[name]}'",
        )
        assert found == [after], name


def test_one_audit_row_per_moved_session_and_none_for_the_others(
    migrated: Sessions,
) -> None:
    rows = psql(
        migrated.database,
        "select business_id, action, target_type, target_id = business_id, "
        "actor_user_id is null, payload::text from public.audit_events "
        "order by payload->>'from', business_id",
    )
    wanted = sorted(
        f"{migrated.ids[name]}|onboarding.state_moved|onboarding_session|t|t|"
        f'{{"to": "{after}", "from": "{before}", "migration": true}}'
        for name, (before, _turn, after, moved) in CASES.items()
        if moved
    )
    assert sorted(rows) == wanted
    # Two moved, and a payload that obeys `record()`'s format (codes, a flag).
    assert len(rows) == 2


def test_a_moved_session_keeps_what_else_it_held_and_loses_its_editor(
    migrated: Sessions,
) -> None:
    for name, (_before, _turn, _after, moved) in CASES.items():
        found = psql(
            migrated.database,
            "select coalesce(has_sources::text, '') || '|' || skipped::text || '|' || "
            "(updated_by is null)::text from public.onboarding_sessions "
            f"where business_id = '{migrated.ids[name]}'",
        )
        has = "true" if name == "discovery_with_a_turn" else ""
        assert found == [f"{has}|{{location.city}}|{str(moved).lower()}"], name


def test_the_check_holds_the_four_states_and_the_default_is_sources(
    migrated: Sessions,
) -> None:
    (definition,) = psql(
        migrated.database,
        "select pg_get_constraintdef(oid) from pg_constraint "
        "where conname = 'onboarding_sessions_state_check'",
    )
    assert definition.count("'") == 8  # four quoted states, each once
    for state in ("sources", "discovery", "review", "ready"):
        assert f"'{state}'" in definition
    assert "preferences" not in definition
    assert state_default(migrated.database) == ["'sources'::text"]
    business = migrated.ids["ready"]
    cases = {
        "preferences": "update public.onboarding_sessions set state = 'preferences' "
        f"where business_id = '{business}'",
        "created": "update public.onboarding_sessions set state = 'created' "
        f"where business_id = '{business}'",
        "four_ok": "update public.onboarding_sessions set state = 'review' "
        f"where business_id = '{business}'",
    }
    assert sqlstates(migrated.database, cases) == {
        "preferences": "23514",
        "created": "23514",
        "four_ok": None,
    }
    other = migrated.ids["review"]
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
        f"select state from public.onboarding_sessions where business_id = '{other}'",
    ) == ["sources"]
