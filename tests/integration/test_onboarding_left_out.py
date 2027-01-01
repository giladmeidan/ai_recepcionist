"""T370: the migration that keeps which details of a turn were not recorded
(`20270101024500_onboarding_left_out.sql`), proved on a THROWAWAY database, never on the
shared stack. Old rows are untouched; each check refuses its row; no grant and no policy
changes."""

import json
import shutil
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed
from tests.integration.test_onboarding_panels import (
    POLICIES,
    PRIVILEGES,
    Migrated,
    reply,
    run,
    take,
)
from tests.support.throwaway_db import (
    MIGRATIONS,
    apply_migration,
    psql,
    sql_literal,
    throwaway_database,
)

NEW = "20270101024500_onboarding_left_out.sql"
ITEM: dict[str, Any] = {
    "kind": "service",
    "name": "פן",
    "fields": ["price_amount"],
    "reason": "unsure",
}


@pytest.fixture(scope="module")
def migrated(
    auth_users: AuthUsers, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Migrated]:
    before = tmp_path_factory.mktemp("migrations_before")
    for file in sorted(MIGRATIONS.glob("*.sql")):
        if file.name < NEW:
            shutil.copy(file, before / file.name)
    with throwaway_database(
        "t370m_", before, [user.id for user in auth_users]
    ) as database:
        target = Target("throwaway", database, None)  # type: ignore[arg-type]
        (business,) = seed(target, Seed(auth_users[0].id, "left"))
        psql(
            database,
            "insert into public.onboarding_sessions "
            "(business_id, state, chapter, has_sources, started_by, updated_by) "
            f"values ('{business}', 'discovery', 'business', true, "
            f"'{auth_users[0].id}', '{auth_users[0].id}');"
            + reply(business, 1, columns=", refused", values=", 2"),
        )
        policies = psql(database, POLICIES)
        privileges = psql(database, PRIVILEGES)
        apply_migration(database, (MIGRATIONS / NEW).read_text(encoding="utf-8"))
        yield Migrated(database, business, policies, privileges, [100])


def with_items(migrated: Migrated, value: object) -> str:
    return reply(
        migrated.business,
        take(migrated),
        columns=", left_out",
        values=f", {sql_literal(json.dumps(value, ensure_ascii=False))}::jsonb",
    )


def test_an_old_row_keeps_its_count_and_has_no_list(migrated: Migrated) -> None:
    assert psql(
        migrated.database,
        "select refused || ':' || coalesce(left_out::text, 'null') "
        "from public.onboarding_messages where seq = 1",
    ) == ["2:null"]


def test_what_the_code_writes_is_allowed(migrated: Migrated) -> None:
    kinds = (
        "location",
        "hours",
        "service",
        "employee",
        "policy",
        "faq",
        "preferences",
    )
    every = [{**ITEM, "kind": kind} for kind in kinds]
    good: dict[str, object] = {
        "kinds": every,
        "no name, no field": [{**ITEM, "name": None, "fields": []}],
        "reasons": [{**ITEM, "reason": r} for r in ("unsure", "unclear", "later")],
        "fifty long names": [{**ITEM, "name": "א" * 80}] * 50,
    }
    run(migrated, {name: (with_items(migrated, v), None) for name, v in good.items()})


def test_any_other_shape_is_refused(migrated: Migrated) -> None:
    bad: dict[str, object] = {
        "json null": None,
        "object": ITEM,
        "empty": [],
        "fifty-one": [ITEM] * 51,
        "a string": ["פן"],
        "nested": [[ITEM]],
        "an extra key": [{**ITEM, "quote": "x"}],
        "a missing key": [{k: v for k, v in ITEM.items() if k != "reason"}],
        "an unknown kind": [{**ITEM, "kind": "configuration"}],
        "an unknown reason": [{**ITEM, "reason": "x"}],
        "a null reason": [{**ITEM, "reason": None}],
        "an empty name": [{**ITEM, "name": ""}],
        "a long name": [{**ITEM, "name": "א" * 81}],
        "a number as a name": [{**ITEM, "name": 5}],
        "fields that are no list": [{**ITEM, "fields": "x"}],
        "a field that is no name": [{**ITEM, "fields": ["פן"]}],
        "a field that is a number": [{**ITEM, "fields": [5]}],
        "one bad among good": [ITEM, {**ITEM, "reason": "x"}],
    }
    run(migrated, {n: (with_items(migrated, v), "23514") for n, v in bad.items()})


def test_only_an_ending_has_a_list(migrated: Migrated) -> None:
    turn = take(migrated)
    items = f"{sql_literal(json.dumps([ITEM], ensure_ascii=False))}::jsonb"
    into = "insert into public.onboarding_messages (business_id, seq, turn, kind, "
    row = f"values ('{migrated.business}', {turn}, {turn}, "
    owner = (
        f"{into}message_key, body, left_out) "
        f"{row}'owner_message', '{uuid.uuid4()}', 'x', {items})"
    )
    failed = (
        f"{into}failure_code, left_out) {row}'turn_failed', 'model_error', {items})"
    )
    run(
        migrated,
        {"an owner message": (owner, "23514"), "a failed turn": (failed, None)},
    )


def test_no_grant_and_no_policy_changed(migrated: Migrated) -> None:
    assert psql(migrated.database, POLICIES) == migrated.policies_before
    assert psql(migrated.database, PRIVILEGES) == migrated.privileges_before
