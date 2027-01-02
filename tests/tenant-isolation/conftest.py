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
    no_limit_is_used_yet,
    settings,
    stack_is_up,
)
from tests.integration.test_businesses import (
    Target,
    factory,
    http,
    target,
)
from tests.support.booking_sql import booking_sql
from tests.support.migration_window import (
    T043_ABSENT,
    T047_ABSENT,
    job_role_required,
    require_t043,
    require_t047,
    t206_required,
    t207_required,
    worker_login_required,
)
from tests.support.throwaway_db import (
    MIGRATIONS,
    JobPrincipal,
    RoleNames,
    throwaway_database_with_principal,
)

DB_PREFIX = "t009_"

__all__ = [
    "admin_sql",
    "anyio_backend",
    "auth_users",
    "factory",
    "http",
    "no_limit_is_used_yet",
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
def role_names(target: Target, throwaway_principal: JobPrincipal) -> RoleNames:
    """The four roles' names on `target` (T043): the run's stand-ins on `throwaway` in
    mode B, the real ones everywhere else."""
    return throwaway_principal.names if target.name == "throwaway" else RoleNames()


@pytest.fixture
def job_principal(target: Target, throwaway_principal: JobPrincipal) -> JobPrincipal:
    """The job principal of `target`, for the job cases: the worker login (T043; the
    API login can no longer become the job role) and the job role. On `real` these
    cases wait for T043's migrations (the window, which holds T047's too): until then
    they SKIP with the T043 text, which `pytest_sessionfinish` accepts only while
    `worker_login_required()` is false; under CI or REQUIRE_WORKER_LOGIN they FAIL.
    T047's gate still answers first (a database with neither is a failure under its
    own flag)."""
    if target.name == "throwaway":
        return throwaway_principal
    require_t047(target.database)
    require_t043(target.database)
    return JobPrincipal("A", "aibos_job", "aibos_worker", None)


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
    - `touch`: a timestamptz column the update cases move or set to its own value.
    - `absent_on`: the targets (`throwaway`, `real`) where the table may legitimately
      not exist yet, such as a migration not applied to the shared database. The matrix
      skips there, and says so.
    - `grants`: exactly the privileges `authenticated` holds on the table (read column
      aware). The matrix pins the catalog to it, so a grant added or dropped is a
      reviewed edit here, and branches on it: a privilege listed is attacked in its
      granted branch (T101: B's UPDATE or DELETE matches 0 rows, moving B's row to A is
      refused by `with check`, A's own works); one not listed is 42501.
    - `id_insert(business, id, n)`: for a table keyed `(business_id, id)`, the insert of
      one more row into `business` that names `id` (`n` is 0 or 1 and keeps any other
      unique column apart). None for a table with no `id`. The matrix uses it to show
      that an id which exists in another business gets the same answer as a random one.
    - `key_updatable`: False where UPDATE is granted on some columns only and the key is
      not one (T303's claims): moving a row to another business is refused by the
      privilege, before any policy.
    - `bump`: the SET clause of the granted branch's update, for a table whose UPDATE
      policy refuses the plain `touch = touch + 1 day` (T321's blocks: an update must be
      an unblock, by the caller, between the transaction's start and the clock). None:
      the plain bump.
    - `own_split` and `own_prepare`: for a table whose insert needs a row a user cannot
      make (T321: a block names a contact, which only the webhook writes). The first
      `own_split` statements of `own_insert` (the business and its membership) run in a
      transaction of their own, which commits; then `own_prepare(target, business)`
      runs as `postgres`; the rest run in a second transaction. The default 0 changes
      nothing.
    """

    table: str
    key: str
    forged_insert: Callable[[uuid.UUID, uuid.UUID, uuid.UUID], SqlAndParams]
    own_insert: Callable[[uuid.UUID], list[SqlAndParams]]
    seed_row: Callable[[Target, uuid.UUID, uuid.UUID], None] | None = None
    touch: str = "created_at"
    absent_on: frozenset[str] = field(default_factory=frozenset)
    grants: frozenset[str] = frozenset({"SELECT", "INSERT"})
    id_insert: Callable[[uuid.UUID, uuid.UUID, int], SqlAndParams] | None = None
    key_updatable: bool = True
    bump: str | None = None
    own_split: int = 0
    own_prepare: Callable[[Target, uuid.UUID], None] | None = None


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


# T101: the Brain tables and the snapshot tables. Each hook is written by a small
# builder, so an entry is one line of SQL per hook. `:business` is the business, `:id` a
# row id, `{n}` keeps a second inserted row apart where a column is unique.
ALL_FOUR = frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"})
SeedRow = Callable[[Target, uuid.UUID, uuid.UUID], None]
Forge = Callable[[uuid.UUID, uuid.UUID, uuid.UUID], SqlAndParams]
IdInsert = Callable[[uuid.UUID, uuid.UUID, int], SqlAndParams]


def seeded(sql: str) -> SeedRow:
    """`seed_row`: `sql` as `postgres`, with `{business}` and `{owner}` replaced."""

    def seed_row(target: Target, business: uuid.UUID, owner: uuid.UUID) -> None:
        target.sql(
            sql.replace("{business}", str(business)).replace("{owner}", str(owner))
        )

    return seed_row


def forging(sql: str) -> Forge:
    """`forged_insert`: `sql` (with `:business`) naming the attacker's business."""

    def forge(
        business: uuid.UUID, business_owner: uuid.UUID, attacker: uuid.UUID
    ) -> SqlAndParams:
        return sql, {"business": business}

    return forge


def owning(sql: str) -> Callable[[uuid.UUID], list[SqlAndParams]]:
    """`own_insert`: the user's business and membership, then `sql` for it."""

    def own(user: uuid.UUID) -> list[SqlAndParams]:
        return [*own_member(user), (sql, {})]

    return own


def with_id(sql: str) -> IdInsert:
    """`id_insert`: `sql` (with `:business`, `:id`, `{n}`) for one more row."""

    def insert(business: uuid.UUID, row: uuid.UUID, n: int) -> SqlAndParams:
        return sql.replace("{n}", str(n)), {"business": business, "id": row}

    return insert


LOCATION_INSERT = (
    "insert into public.business_locations (business_id, city) "
    "values (:business, 'Tel Aviv')"
)
HOURS_INSERT = (
    "insert into public.business_hours (business_id, weekday, opens_at, closes_at) "
    "values (:business, 1, '09:00', '17:00')"
)
SERVICE_INSERT = (
    "insert into public.services (business_id, name) values (:business, 'Haircut')"
)
EMPLOYEE_INSERT = (
    "insert into public.employees (business_id, name) values (:business, 'Dana')"
)
POLICY_INSERT = (
    "insert into public.policies (business_id, topic, statement) "
    "values (:business, 'cancellation', 'x')"
)
FAQ_INSERT = (
    "insert into public.faqs (business_id, question, answer) "
    "values (:business, 'q', 'a')"
)
PREFERENCES_INSERT = "insert into public.preferences (business_id) values (:business)"
CONFIGURATION_INSERT = (
    "insert into public.receptionist_configuration (business_id) values (:business)"
)
# `published_by` defaults to the caller (auth.uid()), so a user names no column for it;
# `postgres` has no caller, so the seeds name it.
SNAPSHOT_COLUMNS = (
    "business_id, version, schema_version, document, content_hash, size_chars"
)
SNAPSHOT_VALUES = "1, 1, cast('{}' as jsonb), repeat('a', 64), 2"
SNAPSHOT_INSERT = (
    f"insert into public.snapshots ({SNAPSHOT_COLUMNS}) "
    f"values (:business, {SNAPSHOT_VALUES})"
)


ACTIVE_INSERT = (
    "insert into public.active_snapshots (business_id, snapshot_id) "
    "values (:business, :snap)"
)


def own_active_snapshot(user: uuid.UUID) -> list[SqlAndParams]:
    # A pointer needs a snapshot of the same business: the user makes both.
    snapshot_id = uuid.uuid4()
    snapshot = (
        f"insert into public.snapshots (id, {SNAPSHOT_COLUMNS}) "
        f"values (:snap, :business, {SNAPSHOT_VALUES})"
    )
    return [
        *own_member(user),
        (snapshot, {"snap": snapshot_id}),
        (ACTIVE_INSERT, {"snap": snapshot_id}),
    ]


def forge_active_snapshot(
    business: uuid.UUID, business_owner: uuid.UUID, attacker: uuid.UUID
) -> SqlAndParams:
    # A snapshot of the business that is named (it exists as far as the check can tell:
    # the attack must be stopped by the policy, which runs before the key check).
    return ACTIVE_INSERT, {"business": business, "snap": uuid.uuid4()}


def seed_active_snapshot(target: Target, business: uuid.UUID, owner: uuid.UUID) -> None:
    target.sql(
        f"insert into public.snapshots (id, {SNAPSHOT_COLUMNS}, published_by) "
        f"values ('{business}', '{business}', {SNAPSHOT_VALUES}, '{owner}'); "
        "insert into public.active_snapshots (business_id, snapshot_id) "
        f"values ('{business}', '{business}')"
    )


# T105: the conversation tables and the tool tables, all append-only (SELECT and
# INSERT). A conversation pins a snapshot of its own business, so every seed first
# makes one; the snapshot's id, the conversation's id and the business's id are the
# same uuid, so a seed needs no lookup. `{business}` is replaced as in `seeded`.
SEED_CONVERSATION = (
    f"insert into public.snapshots (id, {SNAPSHOT_COLUMNS}, published_by) "
    f"values ('{{business}}', '{{business}}', {SNAPSHOT_VALUES}, '{{owner}}'); "
    "insert into public.conversations (id, business_id, snapshot_id, channel) "
    "values ('{business}', '{business}', '{business}', 'playground'); "
)
CONVERSATION_FOR_SNAPSHOT = (
    "insert into public.conversations (business_id, snapshot_id, channel) "
    "values (:business, :snap, 'playground')"
)
EVENT_INSERT = (
    "insert into public.conversation_events (business_id, conversation_id, seq, turn, "
    "kind, payload, message_key) values (:business, :conv, 1, 1, 'customer_message', "
    "cast('{}' as jsonb), gen_random_uuid())"
)
INVOCATION_INSERT = (
    "insert into public.tool_invocations (business_id, conversation_id, turn, status, "
    "error_code) values (:business, :conv, 1, 'refused', 'unknown_tool')"
)
MESSAGE_INSERT = (
    "insert into public.messages_taken (business_id, conversation_id, customer_name, "
    "phone, message) values (:business, :conv, 'Dana', '+972501234567', 'call me')"
)
HANDOFF_INSERT = (
    "insert into public.handoffs (business_id, conversation_id, reason, summary) "
    "values (:business, :conv, 'asked_for_person', 'wants to talk')"
)
# T309 (ADR-042): what a person writes from the inbox and the resume that gives a chat
# back. An owner or an administrator inserts them, naming themselves (`auth.uid()` is
# the default); every member reads.
STAFF_REPLY_INSERT = (
    "insert into public.staff_replies (business_id, conversation_id, body, client_key) "
    "values (:business, :conv, 'hello', 'k1')"
)
RESUME_INSERT = (
    "insert into public.conversation_resumes (business_id, conversation_id) "
    "values (:business, :conv)"
)
BOOKING_INSERT = booking_sql("cast(:business as uuid)", "cast(:conv as uuid)")
LEAD_INSERT = (
    "insert into public.leads (business_id, conversation_id, customer_name, phone, "
    "service_id, service_name, note) values (:business, :conv, 'Dana', "
    "'+972501234567', null, null, 'wants a colour')"
)


CONNECTION_INSERT = (
    "insert into public.channel_connections (business_id, channel, provider, "
    "provider_account_id) values (:business, 'whatsapp', 'whatsapp_cloud', "
    "'p' || replace(gen_random_uuid()::text, '-', ''))"
)
CONTACT_INSERT = "insert into public.contacts (business_id) values (:business)"
SEED_CONTACT = (
    "insert into public.contacts (id, business_id) "
    "values ('{business}', '{business}'); "
)
IDENTITY_INSERT = (
    "insert into public.contact_identities (business_id, channel, provider_user_id, "
    "contact_id) values (:business, 'whatsapp', 'forged', gen_random_uuid())"
)
CHANNEL_MESSAGE_INSERT = (
    "insert into public.channel_messages (business_id, connection_id, contact_id, "
    "direction, provider_message_id, kind, provider_timestamp) values (:business, "
    "gen_random_uuid(), gen_random_uuid(), 'inbound', 'wamid.forged', 'text', now())"
)

# T321 (ADR-043): a block of a contact. An owner or an administrator inserts one, naming
# three columns (the id, the time and the author are the server's) and lifts it by
# filling the two unblock columns of the open row. The contact is the business's own id
# in these cases (`SEED_CONTACT`), so no lookup is needed.
BLOCK_INSERT = (
    "insert into public.contact_blocks (business_id, contact_id, reason) "
    "values (:business, :business, 'spam')"
)
SEED_BLOCK = (
    SEED_CONTACT
    + "insert into public.contact_blocks (business_id, contact_id, reason, blocked_by) "
    "values ('{business}', '{business}', 'spam', '{owner}'); "
)


# T303 (ADR-033, ADR-034): the calendar connection, its sealed secret, its connect
# attempts and the booking claims. The bytes are made up: a nonce of zeros and a
# "ciphertext" of 0xab, never anything sealed with a real key.
NONCE = "decode(repeat('00', 12), 'hex')"
CIPHERTEXT = "decode(repeat('ab', 32), 'hex')"
INTEGRATION_INSERT = (
    "insert into public.integrations (business_id, provider, scopes) "
    "values (:business, 'google_calendar', array['openid'])"
)
SEED_INTEGRATION = (
    "insert into public.integrations (id, business_id, provider, scopes, "
    "capabilities, account_email, connected_by) values ('{business}', '{business}', "
    "'google_calendar', array['openid'], array['check_availability'], "
    "'seed@example.com', '{owner}'); "
)
CREDENTIAL_INSERT = (
    "insert into public.integration_credentials (business_id, integration_id, "
    f"purpose, key_id, nonce, ciphertext) values (:business, :integration, "
    f"'google_calendar.refresh_token', 'k1', {NONCE}, {CIPHERTEXT})"
)
ATTEMPT_INSERT = (
    "insert into public.integration_connect_attempts (business_id, provider, "
    "state_hash, verifier_key_id, verifier_nonce, verifier_ciphertext, "
    "return_locale, expires_at) values (:business, 'google_calendar', "
    "decode(md5(random()::text) || md5(random()::text), 'hex'), 'k1', "
    f"{NONCE}, {CIPHERTEXT}, 'he', now() + interval '5 minutes')"
)
CLAIM_INSERT = (
    "insert into public.booking_claims (business_id, booking_key, starts_at, "
    "ends_at) values (:business, 'create_booking:' || gen_random_uuid(), "
    "'2027-03-03 08:00+00', '2027-03-03 08:30+00')"
)


def own_credential(user: uuid.UUID) -> list[SqlAndParams]:
    """The user's business, its connection, then the connection's secret."""
    integration = uuid.uuid4()
    return [
        *own_member(user),
        (
            INTEGRATION_INSERT.replace("(business_id,", "(id, business_id,").replace(
                "values (:business,", "values (:integration, :business,"
            ),
            {"integration": integration},
        ),
        (CREDENTIAL_INSERT, {"integration": integration}),
    ]


def forge_credential(
    business: uuid.UUID, business_owner: uuid.UUID, attacker: uuid.UUID
) -> SqlAndParams:
    # The business's own connection id (the seed's): the policy, not the key, refuses.
    return CREDENTIAL_INSERT, {"business": business, "integration": business}


# T318 (ADR-033): the sealed WhatsApp token of a connection. The bytes are made up,
# as T303's.
CHANNEL_CREDENTIAL_INSERT = (
    "insert into public.channel_credentials (business_id, connection_id, purpose, "
    f"key_id, nonce, ciphertext) values (:business, :connection, "
    f"'whatsapp.access_token', 'k1', {NONCE}, {CIPHERTEXT})"
)
SEED_CHANNEL_CREDENTIAL = (
    "insert into public.channel_connections (id, business_id, channel, provider, "
    "provider_account_id) values ('{business}', '{business}', 'whatsapp', "
    "'whatsapp_cloud', 'seed-{business}'); "
    "insert into public.channel_credentials (business_id, connection_id, purpose, "
    f"key_id, nonce, ciphertext) values ('{{business}}', '{{business}}', "
    f"'whatsapp.access_token', 'k1', {NONCE}, {CIPHERTEXT})"
)


def forge_channel_credential(
    business: uuid.UUID, business_owner: uuid.UUID, attacker: uuid.UUID
) -> SqlAndParams:
    # The business's own connection id (the seed's): the policy, not the key, refuses.
    return CHANNEL_CREDENTIAL_INSERT, {"business": business, "connection": business}


def own_channel_credential(user: uuid.UUID) -> list[SqlAndParams]:
    """The user's business, its connection, then the connection's token."""
    connection = uuid.uuid4()
    return [
        *own_member(user),
        (
            CONNECTION_INSERT.replace("(business_id,", "(id, business_id,").replace(
                "values (:business,", "values (:connection, :business,"
            ),
            {"connection": connection},
        ),
        (CHANNEL_CREDENTIAL_INSERT, {"connection": connection}),
    ]


# T347 (ADR-046): our own diary.
DIARY_SETTINGS_INSERT = (
    "insert into public.diary_settings (business_id, mode) values (:business, 'google')"
)
DIARY_STAFF_INSERT = (
    "insert into public.diary_staff (business_id, name) values (:business, 'Noa')"
)
DIARY_OWN_STAFF_INSERT = (
    "insert into public.diary_staff (id, business_id, name) "
    "values (:business, :business, 'Noa')"
)
SEED_DIARY_STAFF = (
    "insert into public.diary_staff (id, business_id, name) "
    "values ('{business}', '{business}', 'Noa'); "
)
DIARY_STAFF_SERVICE_INSERT = (
    "insert into public.diary_staff_services (business_id, staff_id, service_id) "
    "values (:business, :business, gen_random_uuid())"
)
DIARY_STAFF_HOURS_INSERT = (
    "insert into public.diary_staff_hours (business_id, staff_id, weekday, starts_at, "
    "ends_at) values (:business, :business, 2, '09:00', '17:00')"
)
DIARY_TIME_OFF_INSERT = (
    "insert into public.diary_time_off (business_id, starts_at, ends_at) "
    "values (:business, '2027-01-10 08:00+00', '2027-01-11 08:00+00')"
)
DIARY_APPOINTMENT_INSERT = (
    "insert into public.diary_appointments (business_id, staff_id, service_id, "
    "service_name, starts_at, ends_at, customer_name, phone, request_key) values "
    "(:business, :business, :business, 'S', '2027-01-12 08:00+00', "
    "'2027-01-12 09:00+00', 'Noa', '+972509999999', gen_random_uuid())"
)


# T351: the draft the setup offers, one row a business.
DIARY_DRAFT_INSERT = (
    "insert into public.diary_drafts (business_id, state) values (:business, 'open')"
)


# T354: which appointment was copied to Google under which event id. The appointment's
# id is the business's too.
DIARY_COPY_INSERT = (
    "insert into public.diary_copies (business_id, event_id, appointment_id, account) "
    "values (:business, 'c0001', :business, repeat('0', 64))"
)
DIARY_OWN_APPOINTMENT_INSERT = DIARY_APPOINTMENT_INSERT.replace(
    "(business_id, staff_id,", "(id, business_id, staff_id,"
).replace("(:business, :business,", "(:business, :business, :business,")


# T394: who waits for a free time.
DIARY_WAITLIST_INSERT = (
    "insert into public.diary_waitlist (business_id, customer_name, phone, service_id, "
    "any_time, first_day, last_day) values (:business, 'Noa', '+972509999999', "
    "gen_random_uuid(), true, '2027-01-10', '2027-02-09')"
)


def own_diary_copy(user: uuid.UUID) -> list[SqlAndParams]:
    return [
        *own_diary(DIARY_OWN_APPOINTMENT_INSERT)(user),
        (DIARY_COPY_INSERT, {}),
    ]


def own_diary(sql: str) -> Callable[[uuid.UUID], list[SqlAndParams]]:
    """`own_insert` for a row that hangs off a person: the business, the membership, a
    person whose id is the business's, then `sql`."""

    def own(user: uuid.UUID) -> list[SqlAndParams]:
        return [*own_member(user), (DIARY_OWN_STAFF_INSERT, {}), (sql, {})]

    return own


# T452: the billing tables.
ACCOUNT_INSERT = (
    "insert into public.billing_accounts (business_id, legal_name) "
    "values (:business, 'x')"
)
SUBSCRIPTION_INSERT = (
    "insert into public.billing_subscriptions (business_id, status, cycle, "
    "anchor_date, catalog_version, trial_ends_at) values (:business, 'trialing', "
    "'monthly', '2027-01-01', 1, '2027-01-15 00:00+00')"
)
SEED_SUBSCRIPTION = (
    "insert into public.billing_subscriptions (id, business_id, status, cycle, "
    "anchor_date, catalog_version, trial_ends_at) values ('{business}', '{business}', "
    "'trialing', 'monthly', '2027-01-01', 1, '2027-01-15 00:00+00'); "
)
ITEM_INSERT = (
    "insert into public.billing_subscription_items (business_id, subscription_id, "
    "price_id, active_from) values (:business, :business, "
    "'plan.placeholder.monthly.ils.v1', '2027-01-01')"
)


# T453: the usage ledger. One immutable row per billable event; every member reads it,
# no user writes it (the job principal inserts).
USAGE_INSERT = (
    "insert into public.usage_events (business_id, metric, quantity, source_kind, "
    "source_id) values (:business, 'receptionist.turn', 1, 'conversation_turn', 'x:1')"
)


# T455: adjustments, closed statements and their lines. An owner or an administrator
# reads them; no user writes them (the job principal does).
ADJUSTMENT_INSERT = (
    "insert into public.billing_adjustments (business_id, kind, amount_minor, "
    "currency, reason, source) values "
    "(:business, 'credit', 100, 'ILS', 'x', 'operator')"
)
STATEMENT_INSERT = (
    "insert into public.billing_statements (business_id, subscription_id, "
    "period_number, period_first_day, period_end_day, period_days, period_start, "
    "period_end, catalog_version, currency, net_minor, vat_minor, gross_minor, "
    "vat_basis_points, carry_forward_minor, usage, fingerprint) values (:business, "
    ":business, 1, '2027-02-01', '2027-03-01', 28, '2027-01-31 22:00+00', "
    "'2027-02-28 22:00+00', 1, 'ILS', 0, 0, 0, 1800, 0, cast('{}' as jsonb), "
    "repeat('b', 64))"
)
LINE_INSERT = (
    "insert into public.billing_statement_lines (business_id, statement_id, "
    "position, kind, price_id, quantity, amount_minor, currency) values (:business, "
    ":business, 2, 'base', 'plan.placeholder.monthly.ils.v1', 1, 100, 'ILS')"
)
SEED_STATEMENT = (
    "insert into public.billing_statements (id, business_id, subscription_id, "
    "period_number, period_first_day, period_end_day, period_days, period_start, "
    "period_end, catalog_version, currency, net_minor, vat_minor, gross_minor, "
    "vat_basis_points, carry_forward_minor, usage, fingerprint) values ('{business}', "
    "'{business}', '{business}', 0, '2027-01-01', '2027-02-01', 31, "
    "'2026-12-31 22:00+00', '2027-01-31 22:00+00', 1, 'ILS', 10000, 1800, 11800, 1800, "
    "0, cast('{}' as jsonb), repeat('a', 64)); "
)


# T457: the card on file and the charges. An owner or an administrator reads them; no
# user
# writes them (the job principal does).
METHOD_INSERT = (
    "insert into public.billing_payment_methods (business_id, provider, key_id, nonce, "
    "ciphertext, last_four, expiry_month, expiry_year) values (:business, 'fake', "
    "'k1', decode('000000000000000000000000', 'hex'), "
    "decode('00000000000000000000000000000000000000', 'hex'), '4242', 12, 2030)"
)
SEED_METHOD = (
    "insert into public.billing_payment_methods (id, business_id, provider, key_id, "
    "nonce, ciphertext, last_four, expiry_month, expiry_year) values ('{business}', "
    "'{business}', 'fake', 'k1', decode('000000000000000000000000', 'hex'), "
    "decode('00000000000000000000000000000000000000', 'hex'), '4242', 12, 2030); "
)
CHARGE_INSERT = (
    "insert into public.billing_charges (business_id, statement_id, attempt, "
    "idempotency_key, amount_minor, currency) values (:business, :business, 2, "
    "concat(cast(:business as text), chr(58), '2'), 100, 'ILS')"
)
SEED_CHARGE = (
    "insert into public.billing_charges (business_id, statement_id, attempt, "
    "idempotency_key, amount_minor, currency) values ('{business}', '{business}', 1, "
    "'{business}:1', 11800, 'ILS'); "
)


def no_user_insert(user: uuid.UUID) -> list[SqlAndParams]:
    """`own_insert` of a table `authenticated` cannot insert into (the webhook and the
    worker write it as the job role): there is no row a user makes."""
    return []


def own_block(user: uuid.UUID) -> list[SqlAndParams]:
    """T321: the user's business and membership (the first two statements, run and
    committed apart: `own_split`), then a block of the contact `prepare_contact`
    made."""
    return [*own_member(user), (BLOCK_INSERT, {})]


def prepare_contact(target: Target, business: uuid.UUID) -> None:
    """T321 `own_prepare`: a contact of the user's new business, as `postgres`: only the
    webhook and the worker make one."""
    target.sql(SEED_CONTACT.replace("{business}", str(business)))


def own_conversation_rows(sql: str) -> Callable[[uuid.UUID], list[SqlAndParams]]:
    """`own_insert` for a table that hangs off a conversation: the user's business and
    membership, a snapshot, a conversation, then `sql` (with `:conv`) for it."""

    def own(user: uuid.UUID) -> list[SqlAndParams]:
        snapshot_id, conversation_id = uuid.uuid4(), uuid.uuid4()
        snapshot = (
            f"insert into public.snapshots (id, {SNAPSHOT_COLUMNS}) "
            f"values (:snap, :business, {SNAPSHOT_VALUES})"
        )
        conversation = (
            "insert into public.conversations (id, business_id, snapshot_id, channel) "
            "values (:conv, :business, :snap, 'playground')"
        )
        return [
            *own_member(user),
            (snapshot, {"snap": snapshot_id}),
            (conversation, {"conv": conversation_id, "snap": snapshot_id}),
            (sql, {"conv": conversation_id}),
        ]

    return own


def forging_conversation(sql: str) -> Forge:
    """`forged_insert` for those tables: names the attacker's business and a
    conversation id (a policy refuses before any key is checked)."""

    def forge(
        business: uuid.UUID, business_owner: uuid.UUID, attacker: uuid.UUID
    ) -> SqlAndParams:
        return sql, {"business": business, "conv": business}

    return forge


def forge_conversation(
    business: uuid.UUID, business_owner: uuid.UUID, attacker: uuid.UUID
) -> SqlAndParams:
    sql = (
        "insert into public.conversations (business_id, snapshot_id, channel) "
        "values (:business, :business, 'playground')"
    )
    return sql, {"business": business}


def own_conversation(user: uuid.UUID) -> list[SqlAndParams]:
    snapshot_id = uuid.uuid4()
    snapshot = (
        f"insert into public.snapshots (id, {SNAPSHOT_COLUMNS}) "
        f"values (:snap, :business, {SNAPSHOT_VALUES})"
    )
    return [
        *own_member(user),
        (snapshot, {"snap": snapshot_id}),
        (CONVERSATION_FOR_SNAPSHOT, {"snap": snapshot_id}),
    ]


def conversation_child(row_sql: str) -> SeedRow:
    """`seed_row` for a table that hangs off a conversation (its id is the business)."""
    return seeded(
        SEED_CONVERSATION
        + row_sql.replace(":business", "'{business}'").replace(":conv", "'{business}'")
    )


# T306 (ADR-036): the simulation tables. A run pins a snapshot of its own business; the
# seeds reuse `SEED_CONVERSATION`'s (snapshot id = business id) and name the run's id
# the same, so a seed needs no lookup. A user inserts a run (owner or administrator,
# naming themselves) and only reads results (the job role writes them).
RUN_COLUMNS = (
    "business_id, snapshot_id, mode, scenario_count, generator_version, "
    "prompt_version, clock_at"
)
RUN_VALUES = "'text', 3, 'scenarios-v1', 'receptionist-v7', '2027-03-01 08:00+00'"
RUN_INSERT = (
    f"insert into public.simulation_runs ({RUN_COLUMNS}) "
    f"values (:business, :snap, {RUN_VALUES})"
)
RESULT_INSERT = (
    "insert into public.simulation_results (business_id, run_id, scenario_key, "
    "ordinal, kind, passed, checks) values (:business, :business, 'unknown', 1, "
    "'unknown', true, cast('[]' as jsonb))"
)
SEED_RUN = (
    SEED_CONVERSATION
    + "insert into public.simulation_runs (id, business_id, snapshot_id, mode, "
    "scenario_count, generator_version, prompt_version, clock_at, started_by) values "
    "('{business}', '{business}', '{business}', 'text', 3, 'scenarios-v1', "
    "'receptionist-v7', '2027-03-01 08:00+00', '{owner}'); "
)


def own_run(user: uuid.UUID) -> list[SqlAndParams]:
    """The user's business and membership, a snapshot, then a run on it."""
    snapshot_id = uuid.uuid4()
    snapshot = (
        f"insert into public.snapshots (id, {SNAPSHOT_COLUMNS}) "
        f"values (:snap, :business, {SNAPSHOT_VALUES})"
    )
    return [
        *own_member(user),
        (snapshot, {"snap": snapshot_id}),
        (RUN_INSERT, {"snap": snapshot_id}),
    ]


def forge_run(
    business: uuid.UUID, business_owner: uuid.UUID, attacker: uuid.UUID
) -> SqlAndParams:
    return RUN_INSERT, {"business": business, "snap": business}


# T201: `proposals`. A row an owner's save made is the simplest valid one: owner,
# approved, decided by the caller, with a change id, its row and its `after`.
# `auth.uid()` is the caller's own id, so the policy alone refuses the forged insert.
PROPOSAL_COLUMNS = (
    "business_id, kind, entry_id, status, source, change_id, decided_by, decided_at, "
    "after"
)
PROPOSAL_INSERT = (
    f"insert into public.proposals ({PROPOSAL_COLUMNS}) values (:business, 'service', "
    "gen_random_uuid(), 'approved', 'owner', gen_random_uuid(), auth.uid(), now(), "
    'cast(\'{"name": "x"}\' as jsonb))'
)


# T203: the owner's nones (SELECT, INSERT, DELETE: said or taken back, never edited),
# the setup session (one per business, UPDATE but never DELETE) and its messages
# (append-only). A message hangs off its business's session, so the user makes both.
# Absent from `real` until the merge window.
NONE_INSERT = (
    "insert into public.brain_nones (business_id, kind, field) "
    "values (:business, 'location', 'website')"
)
SESSION_INSERT = (
    "insert into public.onboarding_sessions (business_id) values (:business)"
)
ONBOARDING_MESSAGE_INSERT = (
    "insert into public.onboarding_messages (business_id, seq, turn, kind, "
    "message_key, body) values (:business, 1, 1, 'owner_message', "
    "gen_random_uuid(), 'x')"
)


def own_onboarding_message(user: uuid.UUID) -> list[SqlAndParams]:
    return [*own_member(user), (SESSION_INSERT, {}), (ONBOARDING_MESSAGE_INSERT, {})]


# T206: the uploaded documents and their pages. A source's id is written by the caller
# (the
# key is `(business_id, id)`), its storage path is generated. A page hangs off its
# source,
# so the user makes both; the fixed id keeps one source per business in the statements
# below. `documents` rows never change (SELECT and INSERT only).
SOURCE_ID = "00000000-0000-4000-8000-000000000206"
SOURCE_COLUMNS = (
    "business_id, id, kind, name, file_type, size_bytes, sha256, pages, characters, "
    "pages_without_text"
)
SOURCE_INSERT = (
    f"insert into public.knowledge_sources ({SOURCE_COLUMNS}) values (:business, "
    f"'{SOURCE_ID}', 'file', 'prices.pdf', 'pdf', 10, repeat('a', 64), 1, 5, 0)"
)
DOCUMENT_INSERT = (
    "insert into public.documents (business_id, source_id, position, page_number, "
    f"text) values (:business, '{SOURCE_ID}', 1, 1, 'x')"
)
SEED_SOURCE = (
    f"insert into public.knowledge_sources ({SOURCE_COLUMNS}, created_by) values "
    "('{business}', '{business}', 'file', 'seed.pdf', 'pdf', 10, repeat('b', 64), "
    "1, 5, 0, '{owner}'); "
)


def own_document(user: uuid.UUID) -> list[SqlAndParams]:
    return [*own_member(user), (SOURCE_INSERT, {}), (DOCUMENT_INSERT, {})]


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
    # T104 stage 2.
    IsolationEntry(
        "public.llm_calls",
        "business_id",
        forge_llm_call,
        own_llm_call,
        seed_row=seed_llm_call,
    ),
    # T101: the seven Brain tables (UPDATE and DELETE granted: T102 has no migration
    # slot) and the two snapshot tables (`snapshots` append-only, `active_snapshots`
    # UPDATE but never DELETE). Absent from `real` until the merge window.
    IsolationEntry(
        "public.business_locations",
        "business_id",
        forging(LOCATION_INSERT),
        owning(LOCATION_INSERT),
        seed_row=seeded(
            "insert into public.business_locations (business_id, city) "
            "values ('{business}', 'Haifa')"
        ),
        grants=ALL_FOUR,
    ),
    IsolationEntry(
        "public.business_hours",
        "business_id",
        forging(HOURS_INSERT),
        owning(HOURS_INSERT),
        seed_row=seeded(
            "insert into public.business_hours (business_id, weekday, opens_at, "
            "closes_at) values ('{business}', 2, '08:00', '16:00')"
        ),
        id_insert=with_id(
            "insert into public.business_hours (business_id, id, on_date, is_closed) "
            "values (:business, :id, date '2031-01-01' + {n}, true)"
        ),
        grants=ALL_FOUR,
    ),
    IsolationEntry(
        "public.services",
        "business_id",
        forging(SERVICE_INSERT),
        owning(SERVICE_INSERT),
        seed_row=seeded(
            "insert into public.services (business_id, name) "
            "values ('{business}', 'Cut')"
        ),
        id_insert=with_id(
            "insert into public.services (business_id, id, name) "
            "values (:business, :id, 'Service {n}')"
        ),
        grants=ALL_FOUR,
    ),
    IsolationEntry(
        "public.employees",
        "business_id",
        forging(EMPLOYEE_INSERT),
        owning(EMPLOYEE_INSERT),
        seed_row=seeded(
            "insert into public.employees (business_id, name) "
            "values ('{business}', 'Noa')"
        ),
        id_insert=with_id(
            "insert into public.employees (business_id, id, name) "
            "values (:business, :id, 'Employee {n}')"
        ),
        grants=ALL_FOUR,
    ),
    IsolationEntry(
        "public.policies",
        "business_id",
        forging(POLICY_INSERT),
        owning(POLICY_INSERT),
        seed_row=seeded(
            "insert into public.policies (business_id, topic, statement) "
            "values ('{business}', 'late_arrival', 'seed')"
        ),
        id_insert=with_id(
            "insert into public.policies (business_id, id, topic, statement) "
            "values (:business, :id, 'topic_{n}', 'x')"
        ),
        grants=ALL_FOUR,
    ),
    IsolationEntry(
        "public.faqs",
        "business_id",
        forging(FAQ_INSERT),
        owning(FAQ_INSERT),
        seed_row=seeded(
            "insert into public.faqs (business_id, question, answer) "
            "values ('{business}', 'seed?', 'seed')"
        ),
        id_insert=with_id(
            "insert into public.faqs (business_id, id, question, answer) "
            "values (:business, :id, 'q{n}', 'a')"
        ),
        grants=ALL_FOUR,
    ),
    IsolationEntry(
        "public.preferences",
        "business_id",
        forging(PREFERENCES_INSERT),
        owning(PREFERENCES_INSERT),
        seed_row=seeded(
            "insert into public.preferences (business_id) values ('{business}')"
        ),
        grants=ALL_FOUR,
    ),
    IsolationEntry(
        "public.receptionist_configuration",
        "business_id",
        forging(CONFIGURATION_INSERT),
        owning(CONFIGURATION_INSERT),
        seed_row=seeded(
            "insert into public.receptionist_configuration (business_id) "
            "values ('{business}')"
        ),
        grants=ALL_FOUR,
    ),
    IsolationEntry(
        "public.snapshots",
        "business_id",
        forging(SNAPSHOT_INSERT),
        owning(SNAPSHOT_INSERT),
        seed_row=seeded(
            f"insert into public.snapshots ({SNAPSHOT_COLUMNS}, published_by) "
            f"values ('{{business}}', {SNAPSHOT_VALUES}, '{{owner}}')"
        ),
        id_insert=with_id(
            "insert into public.snapshots (business_id, id, version, schema_version, "
            "document, content_hash, size_chars) values (:business, :id, 2 + {n}, 1, "
            "cast('{}' as jsonb), repeat('b', 64), 2)"
        ),
    ),
    IsolationEntry(
        "public.active_snapshots",
        "business_id",
        forge_active_snapshot,
        own_active_snapshot,
        seed_row=seed_active_snapshot,
        grants=frozenset({"SELECT", "INSERT", "UPDATE"}),
    ),
    # T105: the conversation tables and the tool tables, append-only.
    IsolationEntry(
        "public.conversations",
        "business_id",
        forge_conversation,
        own_conversation,
        seed_row=seeded(SEED_CONVERSATION),
        id_insert=with_id(
            "insert into public.conversations (business_id, id, snapshot_id, channel) "
            "values (:business, :id, :business, 'simulation')"
        ),
    ),
    IsolationEntry(
        "public.conversation_events",
        "business_id",
        forging_conversation(EVENT_INSERT),
        own_conversation_rows(EVENT_INSERT),
        seed_row=conversation_child(
            "insert into public.conversation_events (business_id, conversation_id, "
            "seq, turn, kind, payload, message_key) values (:business, :conv, 1, 1, "
            "'customer_message', cast('{}' as jsonb), gen_random_uuid())"
        ),
    ),
    IsolationEntry(
        "public.tool_invocations",
        "business_id",
        forging_conversation(INVOCATION_INSERT),
        own_conversation_rows(INVOCATION_INSERT),
        seed_row=conversation_child(
            "insert into public.tool_invocations (business_id, conversation_id, turn, "
            "status, error_code) values (:business, :conv, 1, 'refused', 'seed')"
        ),
        id_insert=with_id(
            "insert into public.tool_invocations (business_id, id, conversation_id, "
            "turn, status, error_code) values (:business, :id, :business, {n} + 1, "
            "'refused', 'unknown_tool')"
        ),
    ),
    IsolationEntry(
        "public.messages_taken",
        "business_id",
        forging_conversation(MESSAGE_INSERT),
        own_conversation_rows(MESSAGE_INSERT),
        seed_row=conversation_child(
            "insert into public.messages_taken (business_id, conversation_id, "
            "customer_name, phone, message) values (:business, :conv, 'Noa', "
            "'+972509999999', 'seed')"
        ),
        id_insert=with_id(
            "insert into public.messages_taken (business_id, id, conversation_id, "
            "customer_name, phone, message) values (:business, :id, :business, "
            "'N{n}', '+972501234567', 'x')"
        ),
    ),
    IsolationEntry(
        "public.handoffs",
        "business_id",
        forging_conversation(HANDOFF_INSERT),
        own_conversation_rows(HANDOFF_INSERT),
        seed_row=conversation_child(
            "insert into public.handoffs (business_id, conversation_id, reason, "
            "summary) values (:business, :conv, 'seed', 'seed')"
        ),
        id_insert=with_id(
            "insert into public.handoffs (business_id, id, conversation_id, reason, "
            "summary) values (:business, :id, :business, 'r{n}', 'x')"
        ),
    ),
    # T309 (ADR-042): staff replies and resumes. Append-only, an owner or an
    # administrator inserts (pinned in the self-check); the job role only reads. Absent
    # from `real` until the merge window.
    IsolationEntry(
        "public.staff_replies",
        "business_id",
        forging_conversation(STAFF_REPLY_INSERT),
        own_conversation_rows(STAFF_REPLY_INSERT),
        seed_row=conversation_child(
            "insert into public.staff_replies (business_id, conversation_id, "
            "author_id, body, client_key) values (:business, :conv, "
            "gen_random_uuid(), 'seed', 'seed')"
        ),
        id_insert=with_id(
            "insert into public.staff_replies (business_id, id, conversation_id, "
            "body, client_key) values (:business, :id, :business, 'x', 'k{n}')"
        ),
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.conversation_resumes",
        "business_id",
        forging_conversation(RESUME_INSERT),
        own_conversation_rows(RESUME_INSERT),
        seed_row=conversation_child(
            "insert into public.conversation_resumes (business_id, conversation_id, "
            "resumed_by) values (:business, :conv, gen_random_uuid())"
        ),
        absent_on=frozenset({"real"}),
    ),
    # T321 (ADR-043): a contact's block periods. Every member reads; an owner or an
    # administrator inserts three named columns and lifts an OPEN block by filling the
    # two unblock columns (pinned in the self-check); no DELETE, no trigger. The job
    # role only reads. A user cannot make the contact a block names, so the insert's
    # positive control prepares it (`own_split`). Absent from `real` until the merge
    # window.
    IsolationEntry(
        "public.contact_blocks",
        "business_id",
        forging(BLOCK_INSERT),
        own_block,
        seed_row=seeded(SEED_BLOCK),
        touch="unblocked_at",
        grants=frozenset({"SELECT", "INSERT", "UPDATE"}),
        key_updatable=False,
        bump="unblocked_at = now(), unblocked_by = auth.uid()",
        own_split=2,
        own_prepare=prepare_contact,
        absent_on=frozenset({"real"}),
    ),
    # T301: what the booking and lead tools write. Append-only, like the tool tables.
    IsolationEntry(
        "public.bookings",
        "business_id",
        forging_conversation(BOOKING_INSERT),
        own_conversation_rows(BOOKING_INSERT),
        seed_row=conversation_child(
            booking_sql(
                "cast(:business as uuid)",
                "cast(:conv as uuid)",
                key="'create_booking:seed'",
                event="'seed1'",
                service_name="'Seed'",
                name="'Noa'",
                phone="'+972509999999'",
            )
        ),
        id_insert=with_id(
            booking_sql(
                "cast(:business as uuid)",
                "cast(:business as uuid)",
                row_id="cast(:id as uuid)",
                key="'create_booking:k{n}'",
                event="'e{n}abc'",
                service_name="'S'",
                name="'N{n}'",
            )
        ),
    ),
    IsolationEntry(
        "public.leads",
        "business_id",
        forging_conversation(LEAD_INSERT),
        own_conversation_rows(LEAD_INSERT),
        seed_row=conversation_child(
            "insert into public.leads (business_id, conversation_id, customer_name, "
            "phone, note) values (:business, :conv, 'Noa', '+972509999999', 'seed')"
        ),
        id_insert=with_id(
            "insert into public.leads (business_id, id, conversation_id, "
            "customer_name, phone, note) values (:business, :id, :business, "
            "'N{n}', '+972501234567', 'x')"
        ),
    ),
    # T315 (ADR-031, ADR-032): the WhatsApp channel. `authenticated` reads all four and
    # inserts `channel_connections` only; the webhook and the worker write the rest as
    # the job role (`test_job_isolation.py`). Absent from `real` until the merge window.
    IsolationEntry(
        "public.channel_connections",
        "business_id",
        forging(CONNECTION_INSERT),
        owning(CONNECTION_INSERT),
        seed_row=seeded(
            "insert into public.channel_connections (id, business_id, channel, "
            "provider, provider_account_id) values ('{business}', '{business}', "
            "'whatsapp', 'whatsapp_cloud', 'seed-{business}')"
        ),
        id_insert=with_id(
            "insert into public.channel_connections (business_id, id, channel, "
            "provider, provider_account_id) values (:business, :id, 'whatsapp', "
            "'whatsapp_cloud', 'sim.n{n}-' || gen_random_uuid())"
        ),
        # T318 (ADR-033): an owner or an administrator inserts a connection (role in the
        # policy) and updates `status` and the card's columns only (`updated_at` is the
        # one the matrix moves); no DELETE (a disconnect is a status).
        touch="updated_at",
        grants=frozenset({"SELECT", "INSERT", "UPDATE"}),
        key_updatable=False,
    ),
    # T318 (ADR-033): the sealed WhatsApp token, an owner's or an administrator's alone,
    # all four verbs.
    IsolationEntry(
        "public.channel_credentials",
        "business_id",
        forge_channel_credential,
        own_channel_credential,
        seed_row=seeded(SEED_CHANNEL_CREDENTIAL),
        touch="updated_at",
        grants=ALL_FOUR,
    ),
    IsolationEntry(
        "public.contacts",
        "business_id",
        forging(CONTACT_INSERT),
        no_user_insert,
        seed_row=seeded(SEED_CONTACT),
        grants=frozenset({"SELECT"}),
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.contact_identities",
        "business_id",
        forging(IDENTITY_INSERT),
        no_user_insert,
        seed_row=seeded(
            SEED_CONTACT + "insert into public.contact_identities (business_id, "
            "channel, provider_user_id, contact_id) values ('{business}', 'whatsapp', "
            "'seed-user', '{business}');"
        ),
        grants=frozenset({"SELECT"}),
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.channel_messages",
        "business_id",
        forging(CHANNEL_MESSAGE_INSERT),
        no_user_insert,
        seed_row=seeded(
            SEED_CONTACT
            + "insert into public.channel_connections (id, business_id, channel, "
            "provider, provider_account_id) values ('{business}', '{business}', "
            "'whatsapp', 'whatsapp_cloud', 'seed-{business}'); "
            "insert into public.channel_messages (business_id, connection_id, "
            "contact_id, direction, provider_message_id, kind, provider_timestamp) "
            "values ('{business}', '{business}', '{business}', 'inbound', "
            "'wamid.seed', 'text', now());"
        ),
        grants=frozenset({"SELECT"}),
        absent_on=frozenset({"real"}),
    ),
    # T303 (ADR-033, ADR-034): the calendar connection (every member reads, an owner or
    # an administrator writes), its sealed secret and its connect attempts (an owner's
    # or an administrator's alone, even to read: `test_a_viewer_or_operator_...` in the
    # matrix), and the booking claims (any member; settled by UPDATE, deleted only by
    # the job principal's sweep, T331).
    # Absent from `real` until the merge window.
    IsolationEntry(
        "public.integrations",
        "business_id",
        forging(INTEGRATION_INSERT),
        owning(INTEGRATION_INSERT),
        seed_row=seeded(SEED_INTEGRATION),
        id_insert=with_id(
            "insert into public.integrations (business_id, id, provider, scopes) "
            "values (:business, :id, 'other_{n}', array['openid'])"
        ),
        touch="updated_at",
        grants=ALL_FOUR,
    ),
    IsolationEntry(
        "public.integration_credentials",
        "business_id",
        forge_credential,
        own_credential,
        seed_row=seeded(
            SEED_INTEGRATION
            + "insert into public.integration_credentials (business_id, "
            "integration_id, purpose, key_id, nonce, ciphertext) values ('{business}', "
            f"'{{business}}', 'google_calendar.refresh_token', 'k1', {NONCE}, "
            f"{CIPHERTEXT})"
        ),
        touch="updated_at",
        grants=ALL_FOUR,
    ),
    IsolationEntry(
        "public.integration_connect_attempts",
        "business_id",
        forging(ATTEMPT_INSERT),
        owning(ATTEMPT_INSERT),
        seed_row=seeded(
            "insert into public.integration_connect_attempts (business_id, provider, "
            "user_id, state_hash, verifier_key_id, verifier_nonce, "
            "verifier_ciphertext, return_locale, expires_at, used_at) values "
            "('{business}', 'google_calendar', '{owner}', "
            "decode(md5('{business}') || md5('{owner}'), 'hex'), 'k1', "
            f"{NONCE}, {CIPHERTEXT}, 'he', now() + interval '10 minutes', now())"
        ),
        id_insert=with_id(
            "insert into public.integration_connect_attempts (business_id, id, "
            "provider, state_hash, verifier_key_id, verifier_nonce, "
            "verifier_ciphertext, return_locale, expires_at) values (:business, :id, "
            "'other_{n}', decode(md5(random()::text) || md5(random()::text), 'hex'), "
            f"'k1', {NONCE}, {CIPHERTEXT}, 'en', now() + interval '5 minutes')"
        ),
        # `used_at`: the seeded attempt was used, so the update cases can move it (a
        # moved `created_at` would break the 10-minute expiry check).
        touch="used_at",
        grants=ALL_FOUR,
    ),
    IsolationEntry(
        "public.booking_claims",
        "business_id",
        forging(CLAIM_INSERT),
        owning(CLAIM_INSERT),
        seed_row=seeded(
            "insert into public.booking_claims (business_id, booking_key, starts_at, "
            "ends_at, outcome, settled_at) values ('{business}', "
            "'create_booking:seed', '2027-03-02 08:00+00', '2027-03-02 08:30+00', "
            "'kept', now())"
        ),
        # No `id_insert`: a user names four columns only (T303 review S1), not the id.
        # `settled_at`: a moved `created_at` would break the lease's 60-second check.
        touch="settled_at",
        grants=frozenset({"SELECT", "INSERT", "UPDATE"}),
        key_updatable=False,
        absent_on=frozenset({"real"}),
    ),
    # T306 (ADR-036): a simulation's runs (a user inserts one, naming themselves; owner
    # or administrator, pinned in the self-check) and its results (the job role writes
    # them; a user only reads). Both append-only. Absent from `real` until the merge
    # window.
    IsolationEntry(
        "public.simulation_runs",
        "business_id",
        forge_run,
        own_run,
        seed_row=seeded(SEED_RUN),
        id_insert=with_id(
            "insert into public.simulation_runs (business_id, id, snapshot_id, mode, "
            "scenario_count, generator_version, prompt_version, clock_at, started_by) "
            "values (:business, :id, :business, 'text', {n} + 1, 'scenarios-v1', "
            "'receptionist-v7', '2027-03-01 08:00+00', auth.uid())"
        ),
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.simulation_results",
        "business_id",
        forging(RESULT_INSERT),
        no_user_insert,
        seed_row=seeded(
            SEED_RUN + "insert into public.simulation_results (business_id, run_id, "
            "scenario_key, ordinal, kind, passed, checks) values ('{business}', "
            "'{business}', 'seed', 1, 'unknown', true, cast('[]' as jsonb)); "
        ),
        grants=frozenset({"SELECT"}),
        absent_on=frozenset({"real"}),
    ),
    # T452 (ADR-038): the buyer's details (an owner's or an administrator's alone, even
    # to read; column grants, no DELETE) and the subscription with its items (every
    # member reads; no user writes them, the job principal does). Absent from `real`
    # until the merge window.
    IsolationEntry(
        "public.billing_accounts",
        "business_id",
        forging(ACCOUNT_INSERT),
        owning(ACCOUNT_INSERT),
        seed_row=seeded(
            "insert into public.billing_accounts (business_id) values ('{business}')"
        ),
        touch="updated_at",
        grants=frozenset({"SELECT", "INSERT", "UPDATE"}),
        key_updatable=False,
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.billing_subscriptions",
        "business_id",
        forging(SUBSCRIPTION_INSERT),
        no_user_insert,
        seed_row=seeded(SEED_SUBSCRIPTION),
        grants=frozenset({"SELECT"}),
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.billing_subscription_items",
        "business_id",
        forging(ITEM_INSERT),
        no_user_insert,
        seed_row=seeded(
            SEED_SUBSCRIPTION
            + "insert into public.billing_subscription_items (business_id, "
            "subscription_id, price_id, active_from) values ('{business}', "
            "'{business}', 'plan.placeholder.monthly.ils.v1', '2027-01-01'); "
        ),
        grants=frozenset({"SELECT"}),
        absent_on=frozenset({"real"}),
    ),
    # T453 (ADR-038): the usage ledger: every member reads; no user writes (the job
    # principal inserts), nobody updates or deletes. Absent from `real` until the merge
    # window.
    IsolationEntry(
        "public.usage_events",
        "business_id",
        forging(USAGE_INSERT),
        no_user_insert,
        seed_row=seeded(
            "insert into public.usage_events (business_id, metric, quantity, "
            "source_kind, source_id) values ('{business}', 'receptionist.turn', 1, "
            "'conversation_turn', 'seed:1'); "
        ),
        touch="recorded_at",
        grants=frozenset({"SELECT"}),
        absent_on=frozenset({"real"}),
    ),
    # T455 (ADR-040): what an operator gives a business, its closed statements and their
    # lines. An owner or an administrator reads them (pinned in the self-check); no user
    # writes them, the job principal appends. Absent from `real` until the merge window.
    IsolationEntry(
        "public.billing_adjustments",
        "business_id",
        forging(ADJUSTMENT_INSERT),
        no_user_insert,
        seed_row=seeded(
            "insert into public.billing_adjustments (business_id, kind, amount_minor, "
            "currency, reason, source) values ('{business}', 'credit', 500, 'ILS', "
            "'seed', 'operator')"
        ),
        grants=frozenset({"SELECT"}),
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.billing_statements",
        "business_id",
        forging(STATEMENT_INSERT),
        no_user_insert,
        seed_row=seeded(SEED_SUBSCRIPTION + SEED_STATEMENT),
        grants=frozenset({"SELECT"}),
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.billing_statement_lines",
        "business_id",
        forging(LINE_INSERT),
        no_user_insert,
        seed_row=seeded(
            SEED_SUBSCRIPTION
            + SEED_STATEMENT
            + "insert into public.billing_statement_lines (business_id, statement_id, "
            "position, kind, price_id, quantity, amount_minor, currency) values "
            "('{business}', '{business}', 1, 'base', "
            "'plan.placeholder.monthly.ils.v1', 1, 10000, 'ILS'); "
        ),
        grants=frozenset({"SELECT"}),
        absent_on=frozenset({"real"}),
    ),
    # T457 (ADR-041): the card on file and the charges on a closed statement. An owner
    # or an
    # administrator reads them (pinned in the self-check); no user writes them, the job
    # principal
    # does. Absent from `real` until the merge window.
    IsolationEntry(
        "public.billing_payment_methods",
        "business_id",
        forging(METHOD_INSERT),
        no_user_insert,
        seed_row=seeded(SEED_METHOD),
        grants=frozenset({"SELECT"}),
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.billing_charges",
        "business_id",
        forging(CHARGE_INSERT),
        no_user_insert,
        seed_row=seeded(SEED_SUBSCRIPTION + SEED_STATEMENT + SEED_CHARGE),
        grants=frozenset({"SELECT"}),
        absent_on=frozenset({"real"}),
    ),
    # T201: the suggestions and the owner's changes. UPDATE but never DELETE.
    IsolationEntry(
        "public.proposals",
        "business_id",
        forging(PROPOSAL_INSERT),
        owning(PROPOSAL_INSERT),
        seed_row=seeded(
            f"insert into public.proposals ({PROPOSAL_COLUMNS}) "
            "values ('{business}', 'service', gen_random_uuid(), 'approved', 'owner', "
            "gen_random_uuid(), '{owner}', now(), cast('{\"name\": \"x\"}' as jsonb))"
        ),
        id_insert=with_id(
            "insert into public.proposals (id, business_id, kind, entry_id, status, "
            "source, change_id, decided_by, decided_at, after) values (:id, :business, "
            "'service', gen_random_uuid(), 'approved', 'owner', gen_random_uuid(), "
            'auth.uid(), now(), cast(\'{"name": "x"}\' as jsonb))'
        ),
        grants=frozenset({"SELECT", "INSERT", "UPDATE"}),
    ),
    # T206: the uploaded documents (UPDATE, never DELETE) and their pages (append-only).
    # Absent from `real` until the merge window.
    IsolationEntry(
        "public.knowledge_sources",
        "business_id",
        forging(SOURCE_INSERT),
        owning(SOURCE_INSERT),
        seed_row=seeded(SEED_SOURCE),
        id_insert=with_id(
            f"insert into public.knowledge_sources ({SOURCE_COLUMNS}) values "
            "(:business, :id, 'file', 'n{n}', 'txt', 10, repeat('{n}', 64), 1, 5, 0)"
        ),
        touch="updated_at",
        grants=frozenset({"SELECT", "INSERT", "UPDATE"}),
        key_updatable=False,  # since T384 (review S2)
    ),
    IsolationEntry(
        "public.documents",
        "business_id",
        forging(DOCUMENT_INSERT),
        own_document,
        seed_row=seeded(
            SEED_SOURCE
            + "insert into public.documents (business_id, source_id, position, "
            "page_number, text) values ('{business}', '{business}', 1, 1, 'seed')"
        ),
        id_insert=with_id(
            "insert into public.documents (business_id, id, source_id, position, "
            "page_number, text) values (:business, :id, :business, 2 + {n}, 2, 'x')"
        ),
    ),
    # T203: the owner's nones, the setup session and its messages.
    IsolationEntry(
        "public.brain_nones",
        "business_id",
        forging(NONE_INSERT),
        owning(NONE_INSERT),
        seed_row=seeded(
            "insert into public.brain_nones (business_id, kind, field, created_by) "
            "values ('{business}', 'preferences', 'greeting', '{owner}')"
        ),
        id_insert=with_id(
            "insert into public.brain_nones (business_id, id, kind) "
            "values (:business, :id, case {n} when 0 then 'faq' else 'employee' end)"
        ),
        grants=frozenset({"SELECT", "INSERT", "DELETE"}),
    ),
    IsolationEntry(
        "public.onboarding_sessions",
        "business_id",
        forging(SESSION_INSERT),
        owning(SESSION_INSERT),
        seed_row=seeded(
            "insert into public.onboarding_sessions (business_id, started_by) "
            "values ('{business}', '{owner}')"
        ),
        touch="updated_at",
        grants=frozenset({"SELECT", "INSERT", "UPDATE"}),
    ),
    IsolationEntry(
        "public.onboarding_messages",
        "business_id",
        forging(ONBOARDING_MESSAGE_INSERT),
        own_onboarding_message,
        seed_row=seeded(
            "insert into public.onboarding_sessions (business_id) "
            "values ('{business}'); "
            "insert into public.onboarding_messages (business_id, seq, turn, kind, "
            "message_key, body, created_by) values ('{business}', 1, 1, "
            "'owner_message', gen_random_uuid(), 'seed', '{owner}')"
        ),
    ),
    # T347 (ADR-046): our own diary. In the seeds a person's id is the business's, so no
    # lookup is needed. Absent from `real` until the merge window.
    IsolationEntry(
        "public.diary_settings",
        "business_id",
        forging(DIARY_SETTINGS_INSERT),
        owning(DIARY_SETTINGS_INSERT),
        seed_row=seeded(
            "insert into public.diary_settings (business_id) values ('{business}')"
        ),
        touch="updated_at",
        grants=frozenset({"SELECT", "INSERT", "UPDATE"}),
        key_updatable=False,
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.diary_staff",
        "business_id",
        forging(DIARY_STAFF_INSERT),
        owning(DIARY_STAFF_INSERT),
        seed_row=seeded(SEED_DIARY_STAFF),
        id_insert=with_id(
            "insert into public.diary_staff (business_id, id, name) "
            "values (:business, :id, 'N{n}')"
        ),
        touch="updated_at",
        grants=frozenset({"SELECT", "INSERT", "UPDATE"}),
        key_updatable=False,
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.diary_staff_services",
        "business_id",
        forging(DIARY_STAFF_SERVICE_INSERT),
        own_diary(DIARY_STAFF_SERVICE_INSERT),
        seed_row=seeded(
            SEED_DIARY_STAFF
            + "insert into public.diary_staff_services (business_id, staff_id, "
            "service_id) values ('{business}', '{business}', '{business}')"
        ),
        grants=frozenset({"SELECT", "INSERT", "DELETE"}),
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.diary_staff_hours",
        "business_id",
        forging(DIARY_STAFF_HOURS_INSERT),
        own_diary(DIARY_STAFF_HOURS_INSERT),
        seed_row=seeded(
            SEED_DIARY_STAFF
            + "insert into public.diary_staff_hours (business_id, staff_id, weekday, "
            "starts_at, ends_at) values ('{business}', '{business}', 1, '09:00', "
            "'17:00')"
        ),
        grants=frozenset({"SELECT", "INSERT", "DELETE"}),
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.diary_time_off",
        "business_id",
        forging(DIARY_TIME_OFF_INSERT),
        owning(DIARY_TIME_OFF_INSERT),
        seed_row=seeded(
            "insert into public.diary_time_off (business_id, starts_at, ends_at) "
            "values ('{business}', '2027-01-10 08:00+00', '2027-01-11 08:00+00')"
        ),
        id_insert=with_id(
            "insert into public.diary_time_off (business_id, id, starts_at, ends_at) "
            "values (:business, :id, '2027-02-1{n} 08:00+00', '2027-02-1{n} 09:00+00')"
        ),
        grants=frozenset({"SELECT", "INSERT", "DELETE"}),
        absent_on=frozenset({"real"}),
    ),
    IsolationEntry(
        "public.diary_appointments",
        "business_id",
        forging(DIARY_APPOINTMENT_INSERT),
        own_diary(DIARY_APPOINTMENT_INSERT),
        seed_row=seeded(
            SEED_DIARY_STAFF
            + DIARY_APPOINTMENT_INSERT.replace(":business", "'{business}'")
        ),
        id_insert=with_id(
            "insert into public.diary_appointments (business_id, id, staff_id, "
            "service_id, service_name, starts_at, ends_at, customer_name, phone, "
            "request_key) values (:business, :id, :business, :business, 'S', "
            "'2027-02-1{n} 08:00+00', '2027-02-1{n} 09:00+00', 'Noa', "
            "'+972509999999', gen_random_uuid())"
        ),
        touch="updated_at",
        grants=frozenset({"SELECT", "INSERT", "UPDATE"}),
        key_updatable=False,
        absent_on=frozenset({"real"}),
    ),
    # T351: read and written by an owner or an administrator; no DELETE.
    IsolationEntry(
        "public.diary_drafts",
        "business_id",
        forging(DIARY_DRAFT_INSERT),
        owning(DIARY_DRAFT_INSERT),
        seed_row=seeded(
            "insert into public.diary_drafts (business_id, state) "
            "values ('{business}', 'open')"
        ),
        touch="updated_at",
        grants=frozenset({"SELECT", "INSERT", "UPDATE"}),
        key_updatable=False,
        absent_on=frozenset({"real"}),
    ),
    # T354: read and written by an owner or an administrator, who switch.
    IsolationEntry(
        "public.diary_copies",
        "business_id",
        forging(DIARY_COPY_INSERT),
        own_diary_copy,
        seed_row=seeded(
            SEED_DIARY_STAFF
            + (DIARY_OWN_APPOINTMENT_INSERT + "; " + DIARY_COPY_INSERT).replace(
                ":business", "'{business}'"
            )
        ),
        touch="updated_at",
        grants=frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        key_updatable=False,
        absent_on=frozenset({"real"}),
    ),
    # T394: the desk writes it; an open request that ends is deleted.
    IsolationEntry(
        "public.diary_waitlist",
        "business_id",
        forging(DIARY_WAITLIST_INSERT),
        owning(DIARY_WAITLIST_INSERT),
        seed_row=seeded(DIARY_WAITLIST_INSERT.replace(":business", "'{business}'")),
        id_insert=with_id(
            "insert into public.diary_waitlist (business_id, id, customer_name, phone, "
            "service_id, any_time, first_day, last_day) values (:business, :id, 'Noa', "
            "'+972509999999', gen_random_uuid(), false, '2027-01-1{n}', '2027-02-09')"
        ),
        touch="updated_at",
        grants=frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        key_updatable=False,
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
        # A table declared absent from `real` is accepted only until the merge window:
        # under CI or REQUIRE_T206 the skip is a failure (review Q4).
        and (
            DECLARED_ABSENT not in str(report.longrepr)
            or t206_required()
            or t207_required()
        )
        # T047's job cases on `real` before the window: accepted by their exact text,
        # and only while the job role is not required (they fail instead when it is).
        and not (T047_ABSENT in str(report.longrepr) and not job_role_required())
        # T043's, the same way, until the worker login is on the shared database.
        and not (T043_ABSENT in str(report.longrepr) and not worker_login_required())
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
