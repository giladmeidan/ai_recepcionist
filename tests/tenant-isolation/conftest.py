"""Tenant-isolation harness (T009): shared fixtures and the isolation registry.

The fixtures are re-exported from the integration tests, never copied, so the harness
runs on the same two targets as T008: `throwaway` (a fresh database with every migration
applied) and `real` (the shared `postgres` database). Users A and B are the two real
users of `auth_users`.

THE ISOLATION REGISTRY. `tests/tenant-isolation` has a hyphen, so no module here can be
imported by another. Shared things are therefore fixtures or hooks in this file:

- `REGISTRY` lists every tenant table and how to forge an insert that names a business.
  `pytest_generate_tests` parametrizes any test with an `entry` argument over it, so a
  registered table cannot skip the matrix.
- `registry_names` gives the self-check the registered names, so a tenant table with no
  entry, or an entry with no table, fails the build (rule T7).

A new tenant table is added here, in the same change as its migration.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest

from tests.integration.conftest import (
    admin_sql,
    anyio_backend,
    auth_users,
    settings,
    stack_is_up,
)
from tests.integration.test_businesses import factory, http, target, throwaway_db

__all__ = [
    "admin_sql",
    "anyio_backend",
    "auth_users",
    "factory",
    "http",
    "settings",
    "stack_is_up",
    "target",
    "throwaway_db",
]


SqlAndParams = tuple[str, dict[str, Any]]


@dataclass(frozen=True)
class IsolationEntry:
    """One tenant table.

    `key` is the column that holds the business's id (`id` for the root, `business_id`
    for every other table). `forged_insert(business, business_owner, attacker)` builds
    the insert the attacker would try: a row that names that business and its owner.
    `absent_on` names the targets (`throwaway`, `real`) where the table may legitimately
    not exist yet, such as a migration that is not applied to the shared database.
    """

    table: str
    key: str
    forged_insert: Callable[[uuid.UUID, uuid.UUID, uuid.UUID], SqlAndParams]
    absent_on: frozenset[str] = field(default_factory=frozenset)


def forge_business(
    business: uuid.UUID, business_owner: uuid.UUID, attacker: uuid.UUID
) -> SqlAndParams:
    # A business has no business_id: "naming" one means claiming its owner as the
    # creator. A fresh id with the attacker as creator would simply be allowed.
    return (
        (
            "insert into public.businesses (id, name, time_zone, category, created_by) "
            "values (:id, 'x', 'UTC', 'other', :creator)"
        ),
        {"id": uuid.uuid4(), "creator": business_owner},
    )


def forge_member(
    business: uuid.UUID, business_owner: uuid.UUID, attacker: uuid.UUID
) -> SqlAndParams:
    return (
        (
            "insert into public.business_members (business_id, user_id, role) "
            "values (:business, :user, 'owner')"
        ),
        {"business": business, "user": attacker},
    )


REGISTRY: tuple[IsolationEntry, ...] = (
    IsolationEntry("public.businesses", "id", forge_business),
    IsolationEntry("public.business_members", "business_id", forge_member),
)


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    if "entry" in metafunc.fixturenames:
        metafunc.parametrize("entry", REGISTRY, ids=[e.table for e in REGISTRY])


@pytest.fixture
def registry_names() -> dict[str, frozenset[str]]:
    """Registered table name -> the targets where it may be absent."""
    return {entry.table: entry.absent_on for entry in REGISTRY}
