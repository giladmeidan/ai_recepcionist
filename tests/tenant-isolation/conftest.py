"""Tenant-isolation harness (T009): shared fixtures and the isolation registry.

The fixtures are re-exported from the integration tests, never copied, so the harness
runs on the same two targets as T008: `throwaway` (a fresh database with every migration
applied) and `real` (the shared `postgres` database). Users A and B are the two real
users of `auth_users`. The throwaway database is built by the shared fixture
(`tests/support/throwaway_db.py`) under this suite's own prefix, `t009_`: the
re-exported `target` fixture asks for `throwaway_db` by name, so it gets the one defined
here.

THE ISOLATION REGISTRY. `tests/tenant-isolation` has a hyphen, so no module here can be
imported by another. Shared things are therefore fixtures or hooks in this file:

- `REGISTRY` lists every tenant table and how to forge an insert that names a business.
  `pytest_generate_tests` parametrizes any test with an `entry` argument over it, so a
  registered table cannot skip the matrix.
- `registry_names` gives the self-check the registered names, so a tenant table with no
  entry, or an entry with no table, fails the build (rule T7). The self-check's
  "finds nothing" test takes its tenant set from the registry too.
- A skip in this directory fails the run (`pytest_sessionfinish`), unless the entry
  declared the table absent from that target (`absent_on`), or it is T047's job case on
  `real` before the migration window (the T047 text, accepted only while neither `CI`
  nor `REQUIRE_JOB_ROLE` is set): a skip is not a pass.

A new tenant table is added here, in the same change as its migration. The entry says:
how to seed one row for a business (`seed_row`, unless T008's `seed` already does),
which column the update case touches, how a user inserts their own row (`own_insert`,
the positive control) and how an attacker forges a row that names another business.

`authenticated` cannot name `public.businesses.id` (T052), so `own_insert(user)` takes
no business id: its first statement creates a business and returns its id (`returning
id`), and every later statement may use `:business` for it. The matrix reads the row
back, and cleans it up, by that returned id."""

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest

from tests.integration.conftest import (
    AuthUser,
    admin_sql,
    anyio_backend,
    auth_users,
    settings,
    stack_is_up,
)
from tests.integration.test_businesses import (
    Target,
    factory,
    http,
    target,
)
from tests.support.migration_window import (
    T047_ABSENT,
    job_role_required,
    require_t047,
)
from tests.support.throwaway_db import (
    MIGRATIONS,
    JobPrincipal,
    throwaway_database_with_principal,
)

DB_PREFIX = "t009_"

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


@pytest.fixture(scope="session")
def throwaway_build(
    auth_users: tuple[AuthUser, AuthUser],
) -> Iterator[tuple[str, JobPrincipal | None]]:
    """A fresh database `t009_*` with every migration applied; dropped at the end. The
    same build as T008's (`throwaway_database`), with this suite's own prefix, so a
    sweep here never touches the T008 tests' databases. It also hands over the job
    principal (T047): the real `aibos_job` and `aibos_api` where the role exists (mode
    A), a throwaway pair where it does not (mode B; refused under CI or
    REQUIRE_JOB_ROLE)."""
    with throwaway_database_with_principal(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as built:
        yield built


@pytest.fixture(scope="session")
def throwaway_db(throwaway_build: tuple[str, JobPrincipal | None]) -> str:
    return throwaway_build[0]


@pytest.fixture(scope="session")
def throwaway_principal(
    throwaway_build: tuple[str, JobPrincipal | None],
) -> JobPrincipal:
    principal = throwaway_build[1]
    assert principal is not None, "the migrations hold no job role file"
    return principal


@pytest.fixture
def job_role(target: Target, throwaway_principal: JobPrincipal) -> str:
    """The job role's name on `target`, whether or not it exists there: a throwaway
    name on `throwaway` (mode B) or `aibos_job`. The self-check needs only the name; it
    finds out from the database whether the T047 objects are applied."""
    return throwaway_principal.role if target.name == "throwaway" else "aibos_job"


@pytest.fixture
def job_principal(target: Target, throwaway_principal: JobPrincipal) -> JobPrincipal:
    """The job principal of `target`, for the job cases. On `real` these cases wait for
    T047's migrations (the window): until then they SKIP with the T047 text, which
    `pytest_sessionfinish` accepts only while `job_role_required()` is false; under CI
    or REQUIRE_JOB_ROLE they FAIL."""
    if target.name == "throwaway":
        return throwaway_principal
    require_t047(target.database)
    return JobPrincipal("A", "aibos_job", "aibos_api", None)


DECLARED_ABSENT = "declared absent in the registry"
SqlAndParams = tuple[str, dict[str, Any]]


@dataclass(frozen=True)
class IsolationEntry:
    """One tenant table.

    - `key`: the column that holds the business's id (`id` for the root, `business_id`
      for every other table).
    - `forged_insert(business, business_owner, attacker)`: the insert the attacker would
      try, a row that names that business and its owner.
    - `own_insert(user)`: the statements, in order, that let `user` create their own
      row for a business that does not exist yet (the positive control for the attack
      above: "refused" must not mean "nobody can insert"). The first creates a business
      and returns its id; later ones may use `:business`.
    - `seed_row(target, business, owner)`: called, as `postgres`, for each of the two
      seeded businesses after T008's `seed` (which writes `businesses` and
      `business_members` only). It must leave exactly one row for the business. None
      means `seed` already does.
    - `touch`: a column the update case sets to its own value.
    - `absent_on`: the targets (`throwaway`, `real`) where the table may legitimately
      not exist yet, such as a migration not applied to the shared database. The matrix
      skips there, and says so.
    """

    table: str
    key: str
    forged_insert: Callable[[uuid.UUID, uuid.UUID, uuid.UUID], SqlAndParams]
    own_insert: Callable[[uuid.UUID], list[SqlAndParams]]
    seed_row: Callable[[Target, uuid.UUID, uuid.UUID], None] | None = None
    touch: str = "created_at"
    absent_on: frozenset[str] = field(default_factory=frozenset)


def forge_business(
    business: uuid.UUID, business_owner: uuid.UUID, attacker: uuid.UUID
) -> SqlAndParams:
    # A business has no business_id: "naming" one means claiming its owner as the
    # creator. The statement names no `id` (T052: naming it is refused for the
    # privilege, and this leg must be refused by the policy), so the creator is the only
    # thing that can make it fail.
    return (
        (
            "insert into public.businesses (name, time_zone, category, created_by) "
            "values ('x', 'UTC', 'other', :creator)"
        ),
        {"creator": business_owner},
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


BUSINESS_INSERT = (
    "insert into public.businesses (name, time_zone, category) "
    "values ('mine', 'UTC', 'other') returning id"
)


def own_business(user: uuid.UUID) -> list[SqlAndParams]:
    return [(BUSINESS_INSERT, {})]


def own_member(user: uuid.UUID) -> list[SqlAndParams]:
    # A membership needs a business the user created (ADR-019), so the user makes both.
    return [
        *own_business(user),
        (
            (
                "insert into public.business_members (business_id, user_id, role) "
                "values (:business, :user, 'owner')"
            ),
            {"user": user},
        ),
    ]


AUDIT_INSERT = (
    "insert into public.audit_events "
    "(business_id, action, target_type, target_id, payload) "
    "values (:business, 'business.created', 'business', :business, "
    "cast('{}' as jsonb))"
)


def seed_audit(target: Target, business: uuid.UUID, owner: uuid.UUID) -> None:
    # As `postgres`: one event per business, naming the actor (a user cannot).
    target.sql(
        "insert into public.audit_events "
        "(business_id, actor_user_id, action, target_type, target_id) values "
        f"('{business}', '{owner}', 'business.created', 'business', '{business}')"
    )


def forge_audit(
    business: uuid.UUID, business_owner: uuid.UUID, attacker: uuid.UUID
) -> SqlAndParams:
    # Only the five granted columns, so the refusal is the policy's ("row-level
    # security"): the attacker names a business it is not a member of.
    return AUDIT_INSERT, {"business": business}


def own_audit(user: uuid.UUID) -> list[SqlAndParams]:
    # An event needs the user to be a member (ADR-019), so the user makes the business
    # and the membership first, then one event naming the five granted columns.
    return [*own_member(user), (AUDIT_INSERT, {})]


# T104: `public.llm_calls`, the cost record of a model call. Every column a user may
# name (the server makes `id` and `created_at`); no content is ever stored in it.
LLM_CALL_INSERT = (
    "insert into public.llm_calls (business_id, provider, requested_model, "
    "reported_model, prompt_version, purpose, input_tokens, output_tokens, "
    "cache_read_tokens, cache_creation_tokens, cost_usd, latency_ms, outcome, "
    "stop_reason, provider_request_id) "
    "values (:business, 'scripted', 'claude-haiku-5-5', 'claude-haiku-5-5', 'v1', "
    "'matrix', 10, 5, 0, 0, 0.0000025, 12, 'ok', 'end_turn', 'req_matrix')"
)


def seed_llm_call(target: Target, business: uuid.UUID, owner: uuid.UUID) -> None:
    # As `postgres`: one call record per business.
    target.sql(
        "insert into public.llm_calls (business_id, provider, requested_model, "
        "prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens, "
        "cache_creation_tokens, cost_usd, latency_ms, outcome) values "
        f"('{business}', 'scripted', 'claude-haiku-5-5', 'v1', 'seed', 1, 1, 0, 0, "
        "0.000001, 1, 'ok')"
    )


def forge_llm_call(
    business: uuid.UUID, business_owner: uuid.UUID, attacker: uuid.UUID
) -> SqlAndParams:
    # Every granted column, so the refusal is the policy's ("row-level security"): the
    # attacker names a business it is not a member of.
    return LLM_CALL_INSERT, {"business": business}


def own_llm_call(user: uuid.UUID) -> list[SqlAndParams]:
    # A call record needs the user to be a member (any role, a viewer included), so the
    # user makes the business and the membership first.
    return [*own_member(user), (LLM_CALL_INSERT, {})]


REGISTRY: tuple[IsolationEntry, ...] = (
    IsolationEntry("public.businesses", "id", forge_business, own_business),
    IsolationEntry("public.business_members", "business_id", forge_member, own_member),
    IsolationEntry(
        "public.audit_events",
        "business_id",
        forge_audit,
        own_audit,
        seed_row=seed_audit,
    ),
    # T104 stage 2. Absent from the shared database until the orchestrator's window
    # applies `20261201165423_llm_calls.sql`; remove the tolerance with the window.
    IsolationEntry(
        "public.llm_calls",
        "business_id",
        forge_llm_call,
        own_llm_call,
        seed_row=seed_llm_call,
        absent_on=frozenset({"real"}),
    ),
)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """A skip in this directory fails the run, unless the entry declared the table
    absent from that target. A stage that skips has not run (a skip is not a pass), and
    `-rs` alone leaves the exit code at 0. Under CI or REQUIRE_BUSINESS_SCHEMA the
    fixtures fail on their own; this makes the local run the same."""
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    skipped = getattr(reporter, "stats", {}).get("skipped", [])
    undeclared = [
        report
        for report in skipped
        if "tenant-isolation" in report.nodeid
        and DECLARED_ABSENT not in str(report.longrepr)
        # T047's job cases on `real` before the window: accepted by their exact text,
        # and only while the job role is not required (they fail instead when it is).
        and not (T047_ABSENT in str(report.longrepr) and not job_role_required())
    ]
    if undeclared and exitstatus == 0:
        print(f"\ntenant-isolation: {len(undeclared)} undeclared skip(s) fail the run:")
        for report in undeclared:
            print(f"  {report.nodeid}: {report.longrepr}")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    if "entry" in metafunc.fixturenames:
        metafunc.parametrize("entry", REGISTRY, ids=[e.table for e in REGISTRY])


@pytest.fixture
def registry_names() -> dict[str, frozenset[str]]:
    """Registered table name -> the targets where it may be absent."""
    return {entry.table: entry.absent_on for entry in REGISTRY}
