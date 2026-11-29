"""Audit events (T010): the migration, its grants and policies, and the create path.

The unit half (`record`'s payload rules, the statement order) is
`apps/api/tests/test_audit.py` and `test_businesses.py`. The isolation matrix and the
self-check's column-grant rule are in `tests/tenant-isolation`.

TWO TARGETS, as T008's tests: `throwaway` (a fresh database `t010_*` with every
migration applied, built by `tests/support/throwaway_db.py`) and `real` (the shared
database). T010's migration is not applied to the shared database before it is merged
(workflow.md); the orchestrator applies it in the merge window. Until then every `real`
case here SKIPS with "the T010 migration is not applied to this database (a skip is not
a pass)", and with `CI` or `REQUIRE_AUDIT_SCHEMA=1` it FAILS
(`tests/support/migration_window.py`). The gate is in the `audit` fixture, so it covers
exactly the cases of this file that need the table.

Setup and read-backs go through `target.sql` (the admin path, `postgres`), by business
id only, never "all rows": the shared database holds other runs' rows. Cleanup is the
`target` fixture's: it deletes the run's businesses and the audit rows go by cascade.
"""

import json
import re
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from aibos_api.core.db import SessionFactory, session_scope
from aibos_api.modules.audit import service
from aibos_api.modules.audit.service import (
    AuditAction,
    AuditTarget,
    record,
)
from aibos_api.modules.identity import businesses
from aibos_api.modules.identity.service import UserContext, user_session_scope
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    bearer,
    factory,
    http,
    read_ids,
    refusal,
    refusal_detail,
    seed,
    target,
)
from tests.support import migration_window
from tests.support.migration_window import (
    AUDIT_ABSENT,
    audit_schema_required,
    require_audit_events,
)
from tests.support.throwaway_db import (
    CLUSTER_WIDE_PINS,
    MIGRATIONS,
    check_migrations,
    cluster_wide_matches,
    normalize_sql,
    sql_literal,
    throwaway_database,
)

__all__ = ["factory", "http", "target"]  # fixtures re-exported, as the isolation suite

pytestmark = pytest.mark.anyio

DB_PREFIX = "t010_"
PREVIOUS_MIGRATION = "20261129145405_drop_rls_probe_and_business_id_grant.sql"
GRANTED_COLUMNS = ("action", "business_id", "payload", "target_id", "target_type")
SERVER_MADE = ("actor_user_id", "created_at", "id")


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t010_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
def audit(target: Target) -> Target:
    """`target`, once the audit table is known to be there. On `real` before the merge
    window this skips (fails under CI or REQUIRE_AUDIT_SCHEMA): a skip is not a pass."""
    if target.name == "real":
        require_audit_events(target.database)
    return target


# --- helpers ----------------------------------------------------------------------


def seed_event(
    target: Target,
    business: uuid.UUID,
    actor: uuid.UUID,
    *,
    action: str = "business.created",
    target_type: str = "business",
    target_id: uuid.UUID | None = None,
    payload: str = "{}",
) -> uuid.UUID:
    """One event as `postgres` (it may name the actor and `id`); returns its id."""
    made = uuid.uuid4()
    target.sql(
        "insert into public.audit_events (id, business_id, actor_user_id, action, "
        "target_type, target_id, payload) values "
        f"('{made}', '{business}', '{actor}', '{action}', '{target_type}', "
        f"'{target_id or business}', {sql_literal(payload)}::jsonb)"
    )
    return made


def event_hashes(target: Target, business: uuid.UUID) -> list[str]:
    """An md5 of each of the business's rows as `postgres` sees them, by business id."""
    return target.sql(
        "select md5(e::text) from public.audit_events e "
        f"where e.business_id = '{business}' order by 1"
    )


FIVE_COLUMNS = (
    "insert into public.audit_events "
    "(business_id, action, target_type, target_id, payload) "
    "values (:business, :action, :target_type, :target_id, cast(:payload as jsonb))"
)


def five(business: uuid.UUID, **changes: Any) -> dict[str, Any]:
    params: dict[str, Any] = {
        "business": business,
        "action": "business.created",
        "target_type": "business",
        "target_id": uuid.uuid4(),
        "payload": "{}",
    }
    return {**params, **changes}


# --- criterion 1: the migration file ----------------------------------------------


def audit_migration() -> tuple[str, str]:
    found = sorted(MIGRATIONS.glob("*_audit_events.sql"))
    assert len(found) == 1, found
    return found[0].name, found[0].read_text(encoding="utf-8")


def test_the_t010_migration_is_new_and_narrow(tmp_path: Path) -> None:
    # True for as long as the file exists: it is compared only with the migrations that
    # sort before it, never "last" and never the set of pins (T052's test does the
    # same). "The throwaway fixture is untouched" is a gate-time check, not a test: the
    # task file's Verification runs `git diff origin/main` on `throwaway_db.py`.
    name, raw = audit_migration()
    assert re.fullmatch(r"\d{14}_[a-z_]+\.sql", name), name
    assert name > PREVIOUS_MIGRATION
    sql = normalize_sql(raw)
    assert re.findall(r"\bcreate\s+(?:unique\s+)?(table|index)\s+(\S+)", sql) == [
        ("table", "public.audit_events"),
        ("index", "audit_events_business_id_created_at_idx"),
    ]
    assert len(re.findall(r"\bcreate\s+policy\b", sql)) == 2
    for word in (r"create\s+(?:or\s+replace\s+)?function", r"trigger", r"role"):
        assert re.search(rf"\b{word}\b", sql) is None, word
    assert re.search(r"\bto\s+(?:anon|public)\b", sql) is None
    # `cascade` once, in the foreign key, and nowhere else (no `drop ... cascade`).
    assert re.findall(r"\bcascade\b", sql) == ["cascade"]
    assert "on delete cascade" in sql
    # Nothing cluster-wide in this file, it is not pinned, and the fixture's scanner
    # accepts it with no pin at all (a directory holding only this file).
    assert cluster_wide_matches(raw) == []
    assert name not in CLUSTER_WIDE_PINS
    (tmp_path / name).write_text(raw, encoding="utf-8")
    assert [m.path.name for m in check_migrations(tmp_path, pins={})] == [name]


# --- criterion 2: shape -----------------------------------------------------------

COLUMNS = [
    "id|uuid|NO|gen_random_uuid()",
    "business_id|uuid|NO|",
    "actor_user_id|uuid|NO|auth.uid()",
    "action|text|NO|",
    "target_type|text|NO|",
    "target_id|uuid|NO|",
    "payload|jsonb|NO|'{}'::jsonb",
    "created_at|timestamp with time zone|NO|now()",
]
# The same text as the migration and the unit test: a value the database would refuse
# cannot ship.
ACTION_PATTERN = r"^[a-z][a-z_]*\.[a-z][a-z_]*$"
TARGET_PATTERN = r"^[a-z][a-z_]*$"


def compact(definition: str) -> str:
    return re.sub(r"[\s()\[\],]+", " ", definition).strip()


def test_audit_events_shape(audit: Target) -> None:
    columns = audit.sql(
        "select column_name, data_type, is_nullable, coalesce(column_default, '') "
        "from information_schema.columns where table_schema = 'public' "
        "and table_name = 'audit_events' order by ordinal_position"
    )
    assert columns == COLUMNS  # and so there is no `updated_at`
    assert audit.sql(
        "select contype, pg_get_constraintdef(oid) from pg_constraint "
        "where conrelid = 'public.audit_events'::regclass and contype in ('p', 'f') "
        "order by 1"
    ) == [
        "f|FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE",
        "p|PRIMARY KEY (id)",
    ]  # and no foreign key on `actor_user_id`
    assert audit.sql(
        "select indexdef from pg_indexes where schemaname = 'public' "
        "and tablename = 'audit_events' and indexname <> 'audit_events_pkey'"
    ) == [
        (
            "CREATE INDEX audit_events_business_id_created_at_idx "
            "ON public.audit_events USING btree (business_id, created_at)"
        )
    ]
    checks = audit.sql(
        "select conname, pg_get_constraintdef(oid) from pg_constraint "
        "where conrelid = 'public.audit_events'::regclass and contype = 'c' order by 1"
    )
    assert [line.split("|")[0] for line in checks] == [
        "audit_events_action_check",
        "audit_events_payload_check",
        "audit_events_target_type_check",
    ]
    by_name = dict(line.split("|", 1) for line in checks)
    for name, pattern in (
        ("audit_events_action_check", ACTION_PATTERN),
        ("audit_events_target_type_check", TARGET_PATTERN),
    ):
        found = re.search(r"~ '(.*)'::text", by_name[name])
        assert found is not None, by_name[name]
        assert found.group(1) == pattern  # the migration's regex is this text
        assert "char_length" in by_name[name] and "<= 64" in by_name[name]
    assert compact(by_name["audit_events_payload_check"]) == compact(
        "CHECK (((jsonb_typeof(payload) = 'object'::text) AND "
        "(octet_length((payload)::text) <= 2048)))"
    )


def test_every_enum_value_passes_the_checks_the_database_holds(audit: Target) -> None:
    # Criterion 11, the database half: the regex is read back from the live constraint.
    patterns = {}
    for name in ("audit_events_action_check", "audit_events_target_type_check"):
        (definition,) = audit.sql(
            "select pg_get_constraintdef(oid) from pg_constraint "
            f"where conrelid = 'public.audit_events'::regclass and conname = '{name}'"
        )
        found = re.search(r"~ '(.*)'::text", definition)
        assert found is not None
        patterns[name] = re.compile(found.group(1))
    for action in AuditAction:
        assert patterns["audit_events_action_check"].search(action.value), action
    for kind in AuditTarget:
        assert patterns["audit_events_target_type_check"].search(kind.value), kind


# --- criterion 3: row security and policies ----------------------------------------


def test_audit_events_row_security_and_two_policies(audit: Target) -> None:
    assert audit.sql(
        "select relrowsecurity, relforcerowsecurity, relowner::regrole "
        "from pg_class where oid = 'public.audit_events'::regclass"
    ) == ["t|t|postgres"]
    assert audit.sql(
        "select policyname, cmd, roles::text, permissive from pg_policies "
        "where schemaname = 'public' and tablename = 'audit_events' order by 1"
    ) == [
        "audit_events_insert|INSERT|{authenticated}|PERMISSIVE",
        "audit_events_select|SELECT|{authenticated}|PERMISSIVE",
    ]
    clauses = "\n".join(
        audit.sql(
            "select coalesce(qual, '') || ' ' || coalesce(with_check, '') "
            "from pg_policies where schemaname = 'public' "
            "and tablename = 'audit_events'"
        )
    )
    assert clauses.count("auth.uid()") >= 3
    assert clauses.count("auth.uid()") == clauses.count("SELECT auth.uid()")
    assert "email" not in clauses.lower()
    assert "phone" not in clauses.lower()


# --- criterion 4: grants -----------------------------------------------------------

TABLE_PRIVILEGES = (
    "SELECT",
    "INSERT",
    "UPDATE",
    "DELETE",
    "TRUNCATE",
    "REFERENCES",
    "TRIGGER",
)
COLUMN_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "REFERENCES")
OTHER_ROLES = ("anon", "service_role", "authenticator", "aibos_api", "aibos_queue")


def test_audit_events_grants_are_exact(audit: Target) -> None:
    assert audit.sql(
        "select relacl::text from pg_class where oid = 'public.audit_events'::regclass"
    ) == ["{postgres=arwdDxtm/postgres,authenticated=r/postgres}"]
    assert audit.sql(
        "select attname, attacl::text from pg_attribute "
        "where attrelid = 'public.audit_events'::regclass and attnum > 0 "
        "and not attisdropped and attacl is not null order by attname"
    ) == [f"{column}|{{authenticated=a/postgres}}" for column in GRANTED_COLUMNS]
    for role in OTHER_ROLES:
        for privilege in TABLE_PRIVILEGES:
            assert audit.sql(
                f"select has_table_privilege('{role}', 'public.audit_events', "
                f"'{privilege}')"
            ) == ["f"], (role, privilege)
        for privilege in COLUMN_PRIVILEGES:
            assert audit.sql(
                f"select has_any_column_privilege('{role}', 'public.audit_events', "
                f"'{privilege}')"
            ) == ["f"], (role, privilege)
    for privilege in ("UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"):
        function = (
            "has_any_column_privilege"
            if privilege in COLUMN_PRIVILEGES
            else "has_table_privilege"
        )
        assert audit.sql(
            f"select {function}('authenticated', 'public.audit_events', '{privilege}')"
        ) == ["f"], privilege
    # PUBLIC is grantee 0, in the table ACL and in every column ACL.
    assert audit.sql(
        "select count(*) from pg_class c, aclexplode(c.relacl) a "
        "where c.oid = 'public.audit_events'::regclass and a.grantee = 0"
    ) == ["0"]
    assert audit.sql(
        "select count(*) from pg_attribute t, aclexplode(t.attacl) a "
        "where t.attrelid = 'public.audit_events'::regclass and a.grantee = 0"
    ) == ["0"]
    held = audit.sql(
        "select a.attname from pg_attribute a "
        "where a.attrelid = 'public.audit_events'::regclass and a.attnum > 0 "
        "and not a.attisdropped and has_column_privilege("
        "'authenticated', a.attrelid, a.attnum, 'INSERT') order by 1"
    )
    assert held == list(GRANTED_COLUMNS)
    assert not set(held) & set(SERVER_MADE)


# --- criterion 5: nobody changes or removes an event --------------------------------


class RollBack(Exception):
    """Raised on purpose after a statement that worked, so its scope rolls back."""


async def rolled_back_sqlstate(
    factory: SessionFactory, who: uuid.UUID | None, sql: str, /, **params: Any
) -> str | None:
    """The SQLSTATE `sql` raised as `who` (None: `aibos_api` with no user context), or
    None if it worked. The transaction never commits: a statement that works is
    rolled back, never kept."""
    try:
        if who is None:
            async with session_scope(factory) as session:
                await session.execute(text(sql), params)
                raise RollBack
        else:
            async with user_session_scope(factory, UserContext(user_id=who)) as db:
                await db.execute(text(sql), params)
                raise RollBack
    except DBAPIError as exc:
        return str(getattr(exc.orig, "sqlstate", None))
    except RollBack:
        return None
    raise AssertionError("unreachable")


CHANGES = (
    "update public.audit_events set payload = '{}' where business_id = :business",
    "update public.audit_events set action = action where business_id = :business",
    "delete from public.audit_events where business_id = :business",
    "truncate public.audit_events",
)


async def test_audit_events_are_append_only(
    audit: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    business_a, business_b = seed(audit, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    seed_event(audit, business_a, user_a.id)
    seed_event(audit, business_b, user_b.id)
    before = [event_hashes(audit, business_a), event_hashes(audit, business_b)]
    assert len(before[0]) == len(before[1]) == 1
    # Every statement runs in a transaction that is ALWAYS rolled back, so a regression
    # that granted a privilege fails the test without committing: the unscoped
    # `truncate` would otherwise empty the shared database's audit history (R1, Q7).
    for who in (user_a.id, user_b.id):  # A on its own event, B on A's
        for sql in CHANGES:
            found = await rolled_back_sqlstate(factory, who, sql, business=business_a)
            assert found == "42501", (who, sql)
    for sql in CHANGES:  # `aibos_api` with no user context at all
        found = await rolled_back_sqlstate(factory, None, sql, business=business_a)
        assert found == "42501", sql
    assert [event_hashes(audit, business_a), event_hashes(audit, business_b)] == before


# --- criterion 6: the server makes id, the actor and the time -----------------------


async def test_audit_events_server_made_columns(
    audit: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, _ = auth_users
    (business_a,) = seed(audit, Seed(user_a.id, "A"))
    existing = seed_event(audit, business_a, user_a.id)
    before = event_hashes(audit, business_a)
    named = (
        "insert into public.audit_events (id, business_id, action, target_type, "
        "target_id, payload) values (:id, :business, 'business.created', 'business', "
        ":target_id, cast('{}' as jsonb))"
    )
    # `id`: A's own existing event id and a fresh one give the same refusal, so a held
    # id reveals nothing.
    messages = []
    for chosen in (existing, uuid.uuid4()):
        state, message = await refusal_detail(
            factory,
            user_a.id,
            named,
            id=chosen,
            business=business_a,
            target_id=uuid.uuid4(),
        )
        assert state == "42501"
        messages.append(message)
    assert messages[0] == messages[1]
    assert messages[0] is not None
    assert "permission denied for table audit_events" in messages[0]
    for column, value in (("actor_user_id", ":actor"), ("created_at", "now()")):
        sql = (
            f"insert into public.audit_events ({column}, business_id, action, "
            "target_type, target_id) values "
            f"({value}, :business, 'business.created', 'business', :target_id)"
        )
        params: dict[str, Any] = {"business": business_a, "target_id": uuid.uuid4()}
        if column == "actor_user_id":
            params["actor"] = user_a.id
        assert await refusal(factory, user_a.id, sql, **params) == "42501", column
    assert event_hashes(audit, business_a) == before
    # The control: only the five columns. The actor is the caller, `created_at` is this
    # transaction's `now()`, and `id` is a v4 UUID the server made.
    marker = uuid.uuid4()
    async with user_session_scope(factory, UserContext(user_id=user_a.id)) as db:
        await db.execute(text(FIVE_COLUMNS), five(business_a, target_id=marker))
        now = (await db.execute(text("select now()"))).scalar_one()
    (row,) = audit.sql(
        "select actor_user_id, created_at = "
        f"'{now.isoformat()}'::timestamptz, id from public.audit_events "
        f"where business_id = '{business_a}' and target_id = '{marker}'"
    )
    actor, same_time, made = row.split("|")
    assert actor == str(user_a.id)
    assert same_time == "t"
    assert uuid.UUID(made).version == 4


# --- criterion 8: not a member, or no claims ----------------------------------------


async def test_audit_events_need_membership(
    audit: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    (business_a,) = seed(audit, Seed(user_a.id, "A"))
    seed_event(audit, business_a, user_a.id)
    before = event_hashes(audit, business_a)
    # B belongs to nothing of A's: the policy refuses the insert, and B reads no row.
    state, message = await refusal_detail(
        factory, user_b.id, FIVE_COLUMNS, **five(business_a)
    )
    assert state == "42501"
    assert message is not None and "row-level security" in message
    assert (
        await read_ids(
            factory,
            user_b.id,
            "select id from public.audit_events where business_id = :b",
            b=business_a,
        )
        == []
    )
    # `authenticated` with no claims (T008's fail-closed pattern): the insert is refused
    # by the policy, which runs before NOT NULL (42501, not 23502), and it reads 0 rows.
    with pytest.raises(DBAPIError) as excinfo:
        async with session_scope(factory) as session:
            await session.execute(
                text("select set_config('role', 'authenticated', true)")
            )
            await session.execute(text(FIVE_COLUMNS), five(business_a))
    assert getattr(excinfo.value.orig, "sqlstate", None) == "42501"
    assert "row-level security" in str(excinfo.value.orig)
    async with session_scope(factory) as session:
        await session.execute(text("select set_config('role', 'authenticated', true)"))
        count = await session.execute(text("select count(*) from public.audit_events"))
        assert count.scalar_one() == 0
    assert event_hashes(audit, business_a) == before


# --- criterion 9: value checks ------------------------------------------------------

# jsonb prints `{"k": "<value>"}`: 9 characters around the value.
EDGE_VALUE = "a" * (2048 - 9)


@pytest.mark.parametrize(
    ("label", "changes"),
    [
        ("payload array", {"payload": "[]"}),
        ("payload string", {"payload": '"x"'}),
        ("payload null", {"payload": "null"}),
        ("payload over 2048 bytes", {"payload": json.dumps({"k": EDGE_VALUE + "a"})}),
        ("action upper case", {"action": "Business.Created"}),
        ("action without a dot", {"action": "business"}),
        ("action empty", {"action": ""}),
        ("action trailing newline", {"action": "business.created\n"}),
        ("action 65 characters", {"action": "a" * 33 + "." + "b" * 31}),
        ("target upper case", {"target_type": "Business"}),
        ("target with a space", {"target_type": "a b"}),
        ("target empty", {"target_type": ""}),
        ("target trailing newline", {"target_type": "business\n"}),
        ("target 65 characters", {"target_type": "a" * 65}),
    ],
)
async def test_audit_events_value_checks(
    audit: Target,
    factory: SessionFactory,
    auth_users: AuthUsers,
    label: str,
    changes: dict[str, Any],
) -> None:
    user_a, _ = auth_users
    (business_a,) = seed(audit, Seed(user_a.id, "A"))
    state, message = await refusal_detail(
        factory, user_a.id, FIVE_COLUMNS, **five(business_a, **changes)
    )
    assert state == "23514", (label, message)
    assert audit.sql(
        f"select count(*) from public.audit_events where business_id = '{business_a}'"
    ) == ["0"]


async def test_audit_events_value_checks_accept_the_edges(
    audit: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, _ = auth_users
    (business_a,) = seed(audit, Seed(user_a.id, "A"))
    edge = json.dumps({"k": EDGE_VALUE})
    assert audit.sql(f"select octet_length({sql_literal(edge)}::jsonb::text)") == [
        "2048"
    ]  # exactly the limit: the arithmetic above is not off by one
    for changes in (
        {"payload": edge},
        {"payload": "{}"},
        {"action": "a" * 32 + "." + "b" * 31},  # 64 characters
        {"target_type": "a" * 64},
    ):
        assert (
            await refusal(
                factory, user_a.id, FIVE_COLUMNS, **five(business_a, **changes)
            )
            is None
        ), changes
    assert audit.sql(
        f"select count(*) from public.audit_events where business_id = '{business_a}'"
    ) == ["4"]


# --- `record` against the database --------------------------------------------------


async def test_record_writes_one_row_for_a_member_and_a_stranger_is_refused(
    audit: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    (business_a,) = seed(audit, Seed(user_a.id, "A"))
    marker = uuid.uuid4()

    async def write(who: AuthUser) -> None:
        async with user_session_scope(factory, UserContext(user_id=who.id)) as db:
            await record(
                db,
                business_id=business_a,
                action=AuditAction.BUSINESS_CREATED,
                target_type=AuditTarget.BUSINESS,
                target_id=marker,
                payload={"category": "hair_salon", "count": 2, "ok": True, "n": None},
            )

    with pytest.raises(DBAPIError) as excinfo:
        await write(user_b)
    assert getattr(excinfo.value.orig, "sqlstate", None) == "42501"
    assert audit.sql(
        f"select count(*) from public.audit_events where business_id = '{business_a}'"
    ) == ["0"]
    await write(user_a)
    (row,) = audit.sql(
        "select actor_user_id, action, target_type, payload::text "
        f"from public.audit_events where business_id = '{business_a}'"
    )
    actor, action, kind, payload = row.split("|", 3)
    assert (actor, action, kind) == (str(user_a.id), "business.created", "business")
    assert json.loads(payload) == {
        "category": "hair_salon",
        "count": 2,
        "ok": True,
        "n": None,
    }


# --- criteria 12 and 13: the create path --------------------------------------------


def audit_rows_by_actor(target: Target, user: AuthUser) -> int:
    return int(
        target.sql(
            "select count(*) from public.audit_events "
            f"where actor_user_id = '{user.id}'"
        )[0]
    )


def footprint(target: Target, user: AuthUser) -> tuple[int, int, int]:
    return (
        int(
            target.sql(
                f"select count(*) from public.businesses where created_by = '{user.id}'"
            )[0]
        ),
        int(
            target.sql(
                "select count(*) from public.business_members "
                f"where user_id = '{user.id}'"
            )[0]
        ),
        audit_rows_by_actor(target, user),
    )


async def test_create_business_writes_two_audit_events(
    audit: Target, http: httpx.AsyncClient, auth_users: AuthUsers
) -> None:
    user_a, _ = auth_users
    name = f"סלון {uuid.uuid4().hex}"
    response = await http.post(
        "/v1/businesses",
        json={"name": name, "time_zone": "Asia/Jerusalem", "category": "hair_salon"},
        headers=bearer(user_a),
    )
    assert response.status_code == 201, response.text
    view = response.json()
    assert set(view) == {"id", "name", "time_zone", "category", "role", "created_at"}
    business = uuid.UUID(view["id"])
    rows = audit.sql(
        "select e.action, e.target_type, e.target_id, e.actor_user_id, "
        "e.payload::text, "
        "e.created_at = b.created_at from public.audit_events e "
        f"join public.businesses b on b.id = e.business_id where e.business_id = "
        f"'{business}' order by (e.action <> 'business.created')"
    )
    assert len(rows) == 2, rows
    parsed = [row.split("|", 5) for row in rows]
    created, added = parsed
    assert created[:4] == [
        "business.created",
        "business",
        str(business),
        str(user_a.id),
    ]
    assert json.loads(created[4]) == {
        "category": "hair_salon",
        "time_zone": "Asia/Jerusalem",
    }
    assert added[:4] == [
        "business_member.added",
        "user",
        str(user_a.id),
        str(user_a.id),
    ]
    assert json.loads(added[4]) == {"role": "owner"}
    # One transaction: `now()` is the transaction's start, so all three agree.
    assert created[5] == added[5] == "t"
    assert name not in created[4] + added[4]


def refused_insert_sql() -> str:
    """`record`'s SQL, changed so the DATABASE refuses it: naming `id` is 42501 (T052's
    pattern). A Python-side refusal would not prove the rollback."""
    return service._INSERT_SQL.replace("(business_id,", "(id, business_id,").replace(
        "values (", "values (gen_random_uuid(), "
    )


async def create_and_expect_a_rollback(
    audit: Target,
    http: httpx.AsyncClient,
    user: AuthUser,
    capsys: pytest.CaptureFixture[str],
) -> None:
    name = f"atomic-audit-{uuid.uuid4().hex}"
    before = footprint(audit, user)
    response = await http.post(
        "/v1/businesses",
        json={"name": name, "time_zone": "UTC", "category": "other"},
        headers=bearer(user),
    )
    assert response.status_code == 500, response.text
    assert response.json()["error"]["code"] == "internal_error"
    logged = capsys.readouterr().out
    assert "[SQL: insert into public.audit_events" in logged
    assert "permission denied for table audit_events" in logged
    assert audit.sql(
        f"select count(*) from public.businesses where name = {sql_literal(name)}"
    ) == ["0"]
    assert footprint(audit, user) == before  # no business, member or audit row


async def test_create_business_is_atomic_when_the_audit_write_fails(
    audit: Target,
    http: httpx.AsyncClient,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    user_a, _ = auth_users
    monkeypatch.setattr(service, "_INSERT_SQL", refused_insert_sql())
    await create_and_expect_a_rollback(audit, http, user_a, capsys)


async def test_create_business_rolls_back_the_first_event_when_the_second_fails(
    audit: Target,
    http: httpx.AsyncClient,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # `business.created` is written, then `business_member.added` is refused by the
    # database: the first row must go with the business and the membership. A change
    # that gave each `record` its own savepoint or commit would leave half a history.
    user_a, _ = auth_users
    real_record = record
    written: list[AuditAction] = []

    async def second_event_is_refused(session: Any, **kwargs: Any) -> None:
        if kwargs["action"] is AuditAction.BUSINESS_MEMBER_ADDED:
            monkeypatch.setattr(service, "_INSERT_SQL", refused_insert_sql())
        await real_record(session, **kwargs)
        written.append(kwargs["action"])

    monkeypatch.setattr(businesses, "record", second_event_is_refused)
    await create_and_expect_a_rollback(audit, http, user_a, capsys)
    assert written == [AuditAction.BUSINESS_CREATED]  # the first insert did run


# --- criterion 17: the gate ---------------------------------------------------------


@pytest.mark.parametrize(
    ("env", "required"),
    [
        ({"REQUIRE_AUDIT_SCHEMA": "1"}, True),
        ({"REQUIRE_AUDIT_SCHEMA": "true"}, True),
        ({"REQUIRE_AUDIT_SCHEMA": "yes"}, True),
        ({"REQUIRE_AUDIT_SCHEMA": "0"}, False),
        ({"REQUIRE_AUDIT_SCHEMA": "false"}, False),
        ({"REQUIRE_AUDIT_SCHEMA": ""}, False),
        ({"CI": "true"}, True),
        ({"CI": "false"}, False),
        ({}, False),
    ],
)
def test_a_missing_audit_table_fails_where_it_is_required_and_only_there(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], required: bool
) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_AUDIT_SCHEMA", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert audit_schema_required() is required
    # And the gate itself, on a database that answers "no table": a skip, or a failure.
    monkeypatch.setattr(migration_window, "psql", lambda database, sql: ["f"])
    expected: type[BaseException] = (
        pytest.fail.Exception if required else pytest.skip.Exception
    )
    with pytest.raises(expected) as excinfo:
        require_audit_events("anywhere")
    assert AUDIT_ABSENT in str(excinfo.value)


def test_the_gate_returns_where_the_table_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CI", "true")
    monkeypatch.setattr(migration_window, "psql", lambda database, sql: ["t"])
    require_audit_events("anywhere")  # no skip, no failure, even under CI
