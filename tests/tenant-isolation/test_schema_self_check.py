"""The schema self-check (T009): the catalog read as `postgres`, turned into findings.

The harness fails closed. Every schema, relation and function in the database must be
accounted for; anything that is not is a finding, and the stage fails. Rules (see
`docs/process/testing.md`, "Tenant-isolation harness"):

- Schemas: ours, Supabase's (pinned list), or a finding.
- Relations: tenant (has `business_id`, or is the root `public.businesses`), queue (the
  four `procrastinate` tables, guarded by the queue allowlist), or a finding. There is
  no test-only class any more: T052 dropped T006's probe schema, so a schema of that
  name is an unknown schema. Views, materialized views, partitioned and foreign tables
  are always a finding: a view runs with its owner's rights unless it is
  `security_invoker`, so the first task that needs one teaches the harness the rule.
- T1-T6 for every tenant table, F1-F3 for functions, Q for the queue, R for roles.
  T4r is the column grant of the tables in `COLUMN_GRANT_TABLES`, a short literal map
  (T052 made it for the root, T010 added `public.audit_events`): `authenticated` holds
  INSERT on exactly the listed columns and never on a column the server makes (`id`;
  for `audit_events` also `actor_user_id` and `created_at`); no other column privilege
  for anyone, nothing WITH GRANT OPTION, no table-level INSERT. Column grants on any
  other relation stay a finding. A task that adds a column to one of these tables, or a
  table to the map, edits the literal on purpose (T101, the Brain tables, does).
- T7 (registry): every tenant table has an isolation case, every case has a table.

Why T2 is not "not owned by a login role" (board wording, T007 S7): `postgres` is
itself a LOGIN role with BYPASSRLS and owns every table, so T2 is an allowlist. The
owner is exactly `postgres`, and no API-reachable role is a member of it. FORCE does
not constrain `postgres` (it bypasses RLS); it matters for any other owner, which T2
rules out.

Each rule runs over a plain dict of catalog facts (`load_facts`), so a rule can be tried
on doctored facts, and the mutation cases plant one violation inside a rolled-back
transaction on the throwaway database and run the same inventory in that transaction.
"""

import copy
import importlib.util
import json
import re
import secrets
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from aibos_api.core.settings import load_settings

from tests.integration.test_businesses import Target
from tests.integration.test_queue_schema import ACL_SQL, acl_violation
from tests.integration.test_queue_schema import Target as QueueTarget
from tests.support.migration_window import flag_is_on
from tests.support.throwaway_db import name_pattern, psql, run_psql, sql_literal

Facts = dict[str, Any]

SYSTEM_SCHEMA = r"^pg_"  # pg_catalog, pg_toast, pg_temp_N, pg_toast_temp_N
SUPABASE_MANAGED = frozenset(
    {
        "_realtime",
        "auth",
        "extensions",
        "graphql",
        "graphql_public",
        "pgbouncer",
        "realtime",
        "storage",
        "supabase_functions",
        "supabase_migrations",
        "vault",
    }
)
OUR_SCHEMAS = frozenset({"public", "private", "procrastinate"})
# T006's test-only schema, dropped by T052. Written in two parts on purpose: T052's
# criterion is that the old name appears nowhere in this directory as one word, so the
# exemption cannot creep back in unnoticed.
DROPPED_SCHEMA = "rls" + "_probe"
TENANT_ROOT = "public.businesses"
TENANT_ROOT_KEY = "id"
# T4r: the columns `authenticated` may insert into on the root, as a literal. A task
# that adds a column to `public.businesses` edits this on purpose. `id` is never in it.
ROOT_INSERT_COLUMNS = (
    "category",
    "created_at",
    "created_by",
    "name",
    "time_zone",
    "updated_at",
)
# T010: the same for `public.audit_events`. The server makes `id`, `actor_user_id` and
# `created_at`, so a user names none of them.
AUDIT_INSERT_COLUMNS = (
    "action",
    "business_id",
    "payload",
    "target_id",
    "target_type",
)


class ColumnGrant(NamedTuple):
    """T4r for one table: the exact column-level INSERT set of `authenticated`, and the
    columns the server makes, which it never holds."""

    insert: tuple[str, ...]
    server_made: tuple[str, ...]


# The only tables that may have column grants. A literal, so a new one is a reviewed
# edit of this file (T101 adds the Brain tables). Column grants anywhere else are a
# finding.
COLUMN_GRANT_TABLES: dict[str, ColumnGrant] = {
    TENANT_ROOT: ColumnGrant(ROOT_INSERT_COLUMNS, (TENANT_ROOT_KEY,)),
    "public.audit_events": ColumnGrant(
        AUDIT_INSERT_COLUMNS, ("id", "actor_user_id", "created_at")
    ),
}
QUEUE_TABLES = frozenset(
    f"procrastinate.procrastinate_{name}"
    for name in ("jobs", "events", "periodic_defers", "workers")
)
# Objects owned by `postgres` or an API-reachable role that may exist in a
# Supabase-managed schema (S1), on both targets: the tables the Supabase CLI itself
# creates in `supabase_migrations`. Source: the pinned CLI (3.4.0) runs
# `CREATE TABLE IF NOT EXISTS supabase_migrations.schema_migrations (...)` when it
# applies migrations and `... supabase_migrations.seed_files (path, hash)` the first
# time it seeds. A fresh `supabase start` (CI) seeds, so it has both; an older laptop
# volume may lack `seed_files`, so absence is fine. The list is checked against the
# installed CLI binary by `test_the_cli_owned_allowlist_matches_the_installed_cli`,
# so a laptop cannot hide a CLI change that only a fresh stack would show.
CLI_MIGRATION_TABLES = frozenset(
    {"supabase_migrations.schema_migrations", "supabase_migrations.seed_files"}
)
MANAGED_ALLOWED = CLI_MIGRATION_TABLES
# The stub of Supabase's `auth` schema that T008's fixture makes in the throwaway
# database, owned by `postgres` there only. On `real` those three belong to
# supabase_auth_admin, so a `postgres`-owned one is a finding.
MANAGED_ALLOWED_THROWAWAY = frozenset({"auth.users", "auth.uid()", "auth.jwt()"})
# The one publication Supabase creates. It must publish none of our tables (S5).
PUBLICATIONS_ALLOWED = frozenset({"supabase_realtime"})
# Role memberships among the API-reachable roles (S9): (role, member). Read on the
# shared database; anything else, such as `grant authenticated to anon`, is a finding.
MEMBERSHIPS_ALLOWED = frozenset(
    {
        ("aibos_queue", "aibos_api"),
        ("anon", "authenticator"),
        ("authenticated", "aibos_api"),
        ("authenticated", "authenticator"),
        ("service_role", "authenticator"),
    }
)
# Schema ACLs (S4): the grantees allowed besides the owner, USAGE only, for `public`.
PUBLIC_SCHEMA_GRANTEES = frozenset(
    {"PUBLIC", "postgres", "anon", "authenticated", "service_role"}
)
API_REACHABLE = (
    "aibos_api",
    "authenticated",
    "anon",
    "service_role",
    "authenticator",
    "aibos_queue",
)
QUEUE_FORBIDDEN_ROLES = ("anon", "authenticated", "service_role", "authenticator")
OWNER = "postgres"
# Privileges that skip row-level security or leak a row's existence (TRUNCATE,
# REFERENCES, TRIGGER, MAINTAIN) are never held by a user role. UPDATE and DELETE pass
# here: the matrix's own guard makes the first table granting them add its own case.
USER_PRIVILEGES = frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"})
DEFINERS = {
    "private.is_business_member(uuid)": "authenticated",
    "procrastinate.aibos_enqueue_v1(text, jsonb)": "aibos_api",
}
TOLERATED_SCHEMA = re.compile(r"^aibos_jobs_test_[0-9a-f]{32}$")
SETTING_ROLES = ("aibos_api", "aibos_queue")
# This run's throwaway role names carry a token, so a run that overlaps another one
# (two shells) never sees the other's roles in its leftovers check.
RUN = secrets.token_hex(4)


def schema_filter(alias: str) -> str:
    return (
        f"{alias}.nspname !~ '{SYSTEM_SCHEMA}' "
        f"and {alias}.nspname <> 'information_schema'"
    )


def char_sql(letter: str) -> str:
    return f"'{letter}'::\"char\""


def managed_sql() -> str:
    return "array[" + ", ".join(sql_literal(s) for s in sorted(SUPABASE_MANAGED)) + "]"


def grantee_sql(column: str) -> str:
    return f"case when {column} = 0 then 'PUBLIC' else {column}::regrole::text end"


def acl_sql(acl: str, kind: str, owner: str) -> str:
    """The ACL entries as [[grantee, privilege, grantable]], with a NULL ACL read as
    Postgres's default (`acldefault`): PUBLIC may execute a function nobody has granted
    on. `kind` is a SQL expression for the object type letter."""
    return (
        "(select coalesce(jsonb_agg(jsonb_build_array("
        f"{grantee_sql('a.grantee')}, a.privilege_type, a.is_grantable) "
        "order by a.grantee, a.privilege_type), '[]'::jsonb) "
        f"from aclexplode(coalesce({acl}, acldefault({kind}, {owner}))) a)"
    )


API_ROLES_ARRAY = "array[" + ", ".join(sql_literal(r) for r in API_REACHABLE) + "]"
QUEUE_FORBIDDEN_ARRAY = (
    "array[" + ", ".join(sql_literal(r) for r in QUEUE_FORBIDDEN_ROLES) + "]"
)
RELKIND_ACL = "(case c.relkind when 'S' then 's' else 'r' end)::\"char\""
# Owners whose objects in a Supabase-managed schema we do not expect (S1).
OWNED_BY_US = (
    "array['postgres', " + ", ".join(sql_literal(r) for r in API_REACHABLE) + "]"
)
BUSINESS_ID_ATTNUM = (
    "(select attnum from pg_attribute where attrelid = c.oid "
    "and attname = 'business_id' and not attisdropped)"
)

FACTS_SQL = f"""
select jsonb_build_object(
  'schemas', (
    select coalesce(jsonb_agg(jsonb_build_object(
      'name', n.nspname, 'owner', n.nspowner::regrole::text,
      'acl', {acl_sql("n.nspacl", char_sql("n"), "n.nspowner")}
    ) order by n.nspname), '[]'::jsonb)
    from pg_namespace n where {schema_filter("n")}
  ),
  'relations', (
    select coalesce(jsonb_agg(r order by r->>'schema', r->>'name'), '[]'::jsonb)
    from (
      select jsonb_build_object(
        'schema', n.nspname, 'name', c.relname, 'kind', c.relkind::text,
        'owner', c.relowner::regrole::text,
        'owner_members', (
          select coalesce(jsonb_agg(m.rolname order by m.rolname), '[]'::jsonb)
          from pg_roles m
          where m.rolname = any({API_ROLES_ARRAY})
            and pg_has_role(m.oid, c.relowner, 'MEMBER')
        ),
        'rls', c.relrowsecurity, 'force', c.relforcerowsecurity,
        'business_id', (
          select jsonb_build_object(
            'type', format_type(t.atttypid, t.atttypmod), 'notnull', t.attnotnull)
          from pg_attribute t
          where t.attrelid = c.oid and t.attname = 'business_id' and t.attnum > 0
            and not t.attisdropped
        ),
        'id_is_uuid_pk', exists (
          select 1 from pg_index i join pg_attribute t
            on t.attrelid = i.indrelid and t.attnum = i.indkey[0]
          where i.indrelid = c.oid and i.indisprimary and i.indnatts = 1
            and t.attname = 'id' and t.atttypid = 'uuid'::regtype
        ),
        'fk_to_businesses', exists (
          select 1 from pg_constraint k
          where k.conrelid = c.oid and k.contype = 'f'
            and k.confrelid = to_regclass('public.businesses')
            and k.conkey = array[{BUSINESS_ID_ATTNUM}]
            and k.confkey = array[(select attnum from pg_attribute
              where attrelid = k.confrelid and attname = 'id')]
        ),
        'index_first', exists (
          select 1 from pg_index i
          where i.indrelid = c.oid and i.indisvalid and i.indpred is null
            and i.indkey[0] = {BUSINESS_ID_ATTNUM}
        ),
        'columns', (
          select coalesce(jsonb_agg(t.attname order by t.attnum), '[]'::jsonb)
          from pg_attribute t
          where t.attrelid = c.oid and t.attnum > 0 and not t.attisdropped
        ),
        'rules', (
          select coalesce(jsonb_agg(w.rulename order by w.rulename), '[]'::jsonb)
          from pg_rewrite w where w.ev_class = c.oid and w.rulename <> '_RETURN'
        ),
        'acl', {acl_sql("c.relacl", RELKIND_ACL, "c.relowner")},
        'column_acl', (
          select coalesce(jsonb_agg(jsonb_build_array(
            t.attname, {grantee_sql("a.grantee")}, a.privilege_type, a.is_grantable)
            order by t.attname, a.grantee, a.privilege_type), '[]'::jsonb)
          from pg_attribute t, aclexplode(t.attacl) a
          where t.attrelid = c.oid and t.attacl is not null
        ),
        'policies', (
          select coalesce(jsonb_agg(jsonb_build_object(
            'name', p.polname,
            'roles', (select coalesce(jsonb_agg(
                case when o = 0 then 'public' else o::regrole::text end
                order by o), '[]'::jsonb) from unnest(p.polroles) o),
            'qual', pg_get_expr(p.polqual, p.polrelid),
            'check', pg_get_expr(p.polwithcheck, p.polrelid)
          ) order by p.polname), '[]'::jsonb)
          from pg_policy p where p.polrelid = c.oid
        ),
        'triggers', (
          select coalesce(jsonb_agg(g.tgname order by g.tgname), '[]'::jsonb)
          from pg_trigger g where g.tgrelid = c.oid and not g.tgisinternal
        ),
        'queue_forbidden', (
          select coalesce(jsonb_agg(jsonb_build_array(f.rolname, p)
            order by f.rolname, p), '[]'::jsonb)
          from pg_roles f
            cross join unnest(
              array['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) p
          where f.rolname = any({QUEUE_FORBIDDEN_ARRAY})
            and has_table_privilege(f.oid, c.oid, p)
        )
      ) as r
      from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where c.relkind in ('r', 'p', 'v', 'm', 'f', 'S') and {schema_filter("n")}
        and (n.nspname <> all({managed_sql()}) or {BUSINESS_ID_ATTNUM} is not null
             or c.relowner::regrole::text = any({OWNED_BY_US}))
    ) q
  ),
  'functions', (
    select coalesce(jsonb_agg(jsonb_build_object(
      'schema', n.nspname, 'name', p.proname,
      'sig', n.nspname || '.' || p.proname
        || '(' || oidvectortypes(p.proargtypes) || ')',
      'owner', p.proowner::regrole::text, 'definer', p.prosecdef,
      'config', coalesce(to_jsonb(p.proconfig), '[]'::jsonb),
      'acl', {acl_sql("p.proacl", char_sql("f"), "p.proowner")}
    ) order by n.nspname, p.proname, oidvectortypes(p.proargtypes)), '[]'::jsonb)
    from pg_proc p join pg_namespace n on n.oid = p.pronamespace
    where {schema_filter("n")}
      and (n.nspname <> all({managed_sql()})
           or p.proowner::regrole::text = any({OWNED_BY_US}))
  ),
  'publications', (
    select coalesce(jsonb_agg(jsonb_build_object(
      'name', b.pubname, 'all_tables', b.puballtables,
      'tables', (
        select coalesce(jsonb_agg(n.nspname || '.' || c.relname
          order by n.nspname, c.relname), '[]'::jsonb)
        from pg_publication_rel r join pg_class c on c.oid = r.prrelid
          join pg_namespace n on n.oid = c.relnamespace
        where r.prpubid = b.oid
      ),
      'schemas', (
        select coalesce(jsonb_agg(n.nspname order by n.nspname), '[]'::jsonb)
        from pg_publication_namespace r join pg_namespace n on n.oid = r.pnnspid
        where r.pnpubid = b.oid
      )
    ) order by b.pubname), '[]'::jsonb)
    from pg_publication b
  ),
  'memberships', (
    select coalesce(jsonb_agg(jsonb_build_array(g.rolname, m.rolname)
      order by g.rolname, m.rolname), '[]'::jsonb)
    from (select distinct a.roleid, a.member from pg_auth_members a) a
      join pg_roles g on g.oid = a.roleid join pg_roles m on m.oid = a.member
    where g.rolname = any({API_ROLES_ARRAY}) and m.rolname = any({API_ROLES_ARRAY})
  )
)::text;
"""

# T019's own ACL query (imported, never copied), with its bind parameter filled in.
QUEUE_ACL_BODY = re.sub(r"(?<!:):s\b", sql_literal("procrastinate"), ACL_SQL)
QUEUE_ACL_QUERY = (
    "select coalesce(jsonb_agg(jsonb_build_array("
    "kind, object, grantee, privilege_type)), '[]'::jsonb)::text "
    f"from ({QUEUE_ACL_BODY}) q;"
)


def load_facts(database: str, plant: str = "") -> Facts:
    """The inventory of `database`. With `plant`, the SQL runs first in a transaction
    that is rolled back after the inventory was read, so the planted violation is seen
    and never kept."""
    script = f"begin;\n{plant}\n{FACTS_SQL}\n{QUEUE_ACL_QUERY}\nrollback;\n"
    result = run_psql(database, script)
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 2, result.stdout[:500]
    facts: Facts = json.loads(lines[0])
    facts["queue_acl"] = json.loads(lines[1])
    return facts


def role_setting_rows(names: tuple[str, ...]) -> list[str]:
    """Persistent role settings (`alter role ... set`) for these roles, any database."""
    listed = ", ".join(sql_literal(n) for n in names)
    return psql(
        "postgres",
        "select r.rolname, coalesce(d.datname, '*'), s.setconfig::text "
        "from pg_db_role_setting s join pg_roles r on r.oid = s.setrole "
        "left join pg_database d on d.oid = s.setdatabase "
        f"where r.rolname in ({listed}) order by 1, 2",
    )


# --- classification ---------------------------------------------------------------


def qualified(relation: Mapping[str, Any]) -> str:
    return f"{relation['schema']}.{relation['name']}"


@dataclass(frozen=True)
class Classified:
    tenant: list[dict[str, Any]]
    queue: list[dict[str, Any]]
    sequences: list[dict[str, Any]]
    findings: list[str]


def split_tolerated(
    facts: Facts, target_name: str
) -> tuple[Facts, list[str], list[str]]:
    """On `real` only, leave out schemas named exactly `aibos_jobs_test_<32 hex>`: other
    worktrees' queue tests make them on the shared database (one holds a `business_id`
    table with no RLS). Returns the facts without them, their names, and the findings
    (under CI, any such schema is a finding). `throwaway` tolerates nothing."""
    if target_name != "real":
        return facts, [], []
    names = sorted(
        s["name"] for s in facts["schemas"] if TOLERATED_SCHEMA.match(s["name"])
    )
    kept: Facts = copy.deepcopy(facts)
    kept["schemas"] = [s for s in kept["schemas"] if s["name"] not in names]
    kept["relations"] = [r for r in kept["relations"] if r["schema"] not in names]
    kept["functions"] = [f for f in kept["functions"] if f["schema"] not in names]
    findings = (
        [f"{n}: a tolerated test schema exists, and CI is set (Q7)" for n in names]
        if flag_is_on("CI")
        else []
    )
    return kept, names, findings


def schema_findings(facts: Facts) -> list[str]:
    known = OUR_SCHEMAS | SUPABASE_MANAGED
    return [
        f"unknown schema {s['name']}: classify it in the harness on purpose"
        for s in facts["schemas"]
        if s["name"] not in known
    ]


def managed_findings(facts: Facts, target_name: str) -> list[str]:
    """S1. A Supabase-managed schema is ours to police where `postgres` (BYPASSRLS) or
    an API-reachable role owns something in it: a view there runs as its owner and can
    read every business's rows, and `authenticated` can reach `extensions`. Such an
    object is a finding unless it is on the pinned list."""
    allowed = MANAGED_ALLOWED | (
        MANAGED_ALLOWED_THROWAWAY if target_name == "throwaway" else frozenset()
    )
    found: list[str] = []
    for rel in facts["relations"]:
        if rel["schema"] not in SUPABASE_MANAGED:
            continue
        name = qualified(rel)
        if rel["business_id"] is not None:
            found.append(
                f"{name}: has a business_id column in a schema that is not ours"
            )
        if name not in allowed and rel["owner"] in (OWNER, *API_REACHABLE):
            found.append(
                f"{name}: owned by {rel['owner']} in a Supabase-managed schema [S1]"
            )
    for function in facts["functions"]:
        if function["schema"] not in SUPABASE_MANAGED:
            continue
        if function["sig"] not in allowed:
            found.append(
                f"{function['sig']}: owned by {function['owner']} in a "
                "Supabase-managed schema [S1]"
            )
    return found


def classify(facts: Facts) -> Classified:
    tenant: list[dict[str, Any]] = []
    queue: list[dict[str, Any]] = []
    sequences: list[dict[str, Any]] = []
    findings: list[str] = []
    for rel in facts["relations"]:
        name = qualified(rel)
        if rel["schema"] in SUPABASE_MANAGED:
            continue  # managed_findings
        if rel["kind"] == "S":
            sequences.append(rel)
        elif rel["kind"] != "r":
            findings.append(
                f"{name}: relation kind {rel['kind']!r} (view, materialized view, "
                "partitioned or foreign table) is not supported by the harness yet"
            )
        elif name in QUEUE_TABLES:
            queue.append(rel)
        elif rel["business_id"] is not None or name == TENANT_ROOT:
            tenant.append(rel)
        else:
            findings.append(
                f"{name}: unclassified relation (no business_id, and not listed as "
                "queue)"
            )
    return Classified(tenant, queue, sequences, findings)


# --- tenant rules T1 to T6 ----------------------------------------------------------

AUTH_UID = re.compile(r"auth\.uid\(\)")
WRAPPED_UID = "( SELECT auth.uid() AS uid)"


def is_literal_true(clause: str | None) -> bool:
    return clause is not None and re.sub(r"[\s()]", "", clause).lower() == "true"


def column_grant_findings(rel: Mapping[str, Any], grant: ColumnGrant) -> list[str]:
    """T4r, for a table of `COLUMN_GRANT_TABLES` (T052, widened by T010).

    `authenticated` holds no table-level INSERT (a table grant would reopen the
    server-made columns), holds column-level INSERT on exactly `grant.insert`, never on
    `grant.server_made`, and nobody holds any other column privilege or anything WITH
    GRANT OPTION. The owner's own entries are not looked at."""
    name = qualified(rel)
    found = [
        f"{name}: authenticated holds table-level INSERT, which includes "
        f"{', '.join(grant.server_made)} [T4r]"
        for grantee, privilege, _ in rel["acl"]
        if (grantee, privilege) == ("authenticated", "INSERT")
    ]
    entries = [e for e in rel["column_acl"] if e[1] != OWNER and e[1] != rel["owner"]]
    for column, grantee, privilege, grantable in entries:
        if (grantee, privilege) != ("authenticated", "INSERT"):
            found.append(
                f"{name}: {grantee} holds {privilege} on column {column} [T4r]"
            )
        elif column in grant.server_made:
            found.append(
                f"{name}: authenticated holds INSERT on column {column}, "
                "which the server makes [T4r]"
            )
        if grantable:
            found.append(
                f"{name}: {grantee} holds {privilege} on column {column} "
                "WITH GRANT OPTION [T4r]"
            )
    inserted = sorted(
        column
        for column, grantee, privilege, _ in entries
        if (grantee, privilege) == ("authenticated", "INSERT")
    )
    if inserted != sorted(grant.insert):
        found.append(
            f"{name}: authenticated's column-level INSERT set drifted: {inserted}, "
            f"expected {sorted(grant.insert)} [T4r]"
        )
    return found


def tenant_findings(rel: Mapping[str, Any]) -> list[str]:
    name = qualified(rel)
    found: list[str] = []
    # T1
    if not rel["rls"]:
        found.append(f"{name}: row-level security is off [T1]")
    if not rel["force"]:
        found.append(f"{name}: FORCE ROW LEVEL SECURITY is off [T1]")
    # T2
    if rel["owner"] != OWNER:
        found.append(f"{name}: owner is {rel['owner']}, not {OWNER} [T2]")
    if rel["owner_members"]:
        found.append(
            f"{name}: {', '.join(rel['owner_members'])} can act as its owner [T2]"
        )
    # T3
    if name == TENANT_ROOT:
        if not rel["id_is_uuid_pk"]:
            found.append(f"{name}: `id uuid` is not its primary key [T3]")
    else:
        column = rel["business_id"]
        if column is None or column["type"] != "uuid" or not column["notnull"]:
            found.append(f"{name}: business_id is not `uuid not null` [T3]")
        if not rel["fk_to_businesses"]:
            found.append(
                f"{name}: no single-column foreign key from business_id to "
                "public.businesses(id) [T3]"
            )
        if not rel["index_first"]:
            found.append(f"{name}: no key or index starts with business_id [T3]")
    # T4
    for grantee, privilege, grantable in rel["acl"]:
        if grantee == rel["owner"] or grantee == OWNER:
            continue
        if grantee != "authenticated":
            found.append(f"{name}: {grantee} holds {privilege} [T4]")
        elif privilege not in USER_PRIVILEGES:
            found.append(
                f"{name}: authenticated holds {privilege}, which skips RLS [T4]"
            )
        if grantable:
            found.append(f"{name}: {grantee} holds {privilege} WITH GRANT OPTION [T4]")
    if name in COLUMN_GRANT_TABLES:
        found += column_grant_findings(rel, COLUMN_GRANT_TABLES[name])
    elif rel["column_acl"]:
        columns = sorted({entry[0] for entry in rel["column_acl"]})
        found.append(f"{name}: column-level grants on {', '.join(columns)} [T4]")
    # T5
    for policy in rel["policies"]:
        label = f"{name}: policy {policy['name']}"
        if policy["roles"] != ["authenticated"]:
            found.append(
                f"{label} applies to {policy['roles']}, not exactly authenticated [T5]"
            )
        clauses = [c for c in (policy["qual"], policy["check"]) if c is not None]
        if any(is_literal_true(c) for c in clauses):
            found.append(f"{label} is the literal true [T5]")
        text = " ".join(clauses)
        if len(AUTH_UID.findall(text)) != text.count(WRAPPED_UID):
            found.append(f"{label} calls auth.uid() outside (select auth.uid()) [T5]")
        if re.search(r"email|phone", text, re.IGNORECASE):
            found.append(f"{label} authorizes on email or phone [T5]")
    # T6
    if rel["triggers"]:
        found.append(f"{name}: has user trigger(s) {', '.join(rel['triggers'])} [T6]")
    return found


def rule_findings(facts: Facts) -> list[str]:
    """T6 for every relation we police, tenant or not: a rewrite rule's actions run with
    the table owner's rights (`postgres`, BYPASSRLS), the same hazard as a trigger."""
    return [
        f"{qualified(rel)}: has rewrite rule(s) {', '.join(rel['rules'])} [T6]"
        for rel in facts["relations"]
        if rel["rules"]
    ]


def sequence_findings(classified: Classified) -> list[str]:
    """S5. A sequence leaks counters (so row counts) to whoever can read it. Those of
    `procrastinate` are covered by rule Q's ACL query."""
    return [
        f"{qualified(rel)}: {grantee} holds {privilege} on a sequence [S5]"
        for rel in classified.sequences
        if rel["schema"] != "procrastinate"
        for grantee, privilege, _ in rel["acl"]
        if grantee not in (rel["owner"], OWNER)
    ]


# --- T7: the registry ---------------------------------------------------------------


def registry_findings(
    tenant_tables: set[str], registry: Mapping[str, frozenset[str]], target_name: str
) -> list[str]:
    found = [
        f"{table}: no isolation case in the registry [T7]"
        for table in sorted(tenant_tables - set(registry))
    ]
    found += [
        f"{table}: stale registry entry, no such tenant table [T7]"
        for table in sorted(set(registry) - tenant_tables)
        if target_name not in registry[table]
    ]
    return found


# --- function rules F1 to F3 --------------------------------------------------------


def function_findings(facts: Facts) -> list[str]:
    functions = facts["functions"]
    found: list[str] = []
    # F1: every definer we can see (our schemas, and any owned by postgres elsewhere)
    definers = {f["sig"] for f in functions if f["definer"]}
    found += [
        f"{sig}: SECURITY DEFINER function that is not on the allowed list [F1]"
        for sig in sorted(definers - set(DEFINERS))
    ]
    found += [
        f"{sig}: the expected SECURITY DEFINER function is missing [F1]"
        for sig in sorted(set(DEFINERS) - definers)
    ]
    # F2 (the two are outside `public` by F3, which covers every function in it)
    for function in functions:
        sig = function["sig"]
        if sig not in DEFINERS:
            continue
        if function["config"] != ['search_path=""']:
            found.append(f'{sig}: search_path is {function["config"]}, not "" [F2]')
        if function["owner"] != OWNER:
            found.append(f"{sig}: owner is {function['owner']} [F2]")
        expected = {(OWNER, "EXECUTE"), (DEFINERS[sig], "EXECUTE")}
        entries = {(e[0], e[1]) for e in function["acl"]}
        if entries != expected:
            found.append(
                f"{sig}: ACL is {sorted(entries)}, expected {sorted(expected)} [F2]"
            )
        found += [
            f"{sig}: {grantee} holds {privilege} WITH GRANT OPTION [F2]"
            for grantee, privilege, grantable in function["acl"]
            if grantable and grantee != function["owner"]
        ]
    # F3
    for function in functions:
        schema, sig = function["schema"], function["sig"]
        if schema == "public":
            found.append(f"{sig}: public holds no function [F3]")
        elif schema == "private" and sig not in DEFINERS:
            found.append(f"{sig}: private holds only is_business_member [F3]")
    for rel in facts["relations"]:
        if rel["schema"] == "private":
            found.append(f"{qualified(rel)}: private holds no relation [F3]")
    # functions elsewhere in procrastinate are covered by rule Q
    return found


def schema_acl_findings(facts: Facts) -> list[str]:
    """F3 for `private`, S4 for `public`: nobody but the owner may
    create in them (a role that can create in `public` can shadow what a definer or a
    policy resolves), and nobody holds more than USAGE. `procrastinate` is Q's."""
    found: list[str] = []
    for schema in facts["schemas"]:
        name, entries = schema["name"], schema["acl"]
        if name not in OUR_SCHEMAS:
            continue  # Supabase's own schemas keep their own grants (T041)
        owned = {(e[0], e[1]) for e in entries}
        found += [
            f"schema {name}: {grantee} holds {privilege} WITH GRANT OPTION [S4]"
            for grantee, privilege, grantable in entries
            if grantable and grantee != schema["owner"]
        ]
        if name == "private":
            expected = {
                (OWNER, "USAGE"),
                (OWNER, "CREATE"),
                ("authenticated", "USAGE"),
            }
            if owned != expected:
                found.append(f"schema private: ACL is {sorted(owned)} [F3]")
        elif name == "public":
            for grantee, privilege in sorted(owned):
                if grantee in (schema["owner"], "pg_database_owner"):
                    continue
                if grantee not in PUBLIC_SCHEMA_GRANTEES or privilege != "USAGE":
                    found.append(f"schema public: {grantee} holds {privilege} [S4]")
    return found


def publication_findings(facts: Facts) -> list[str]:
    """S5. A table in a publication is streamed to Realtime, which then has its own
    authorization: a second tenant boundary the harness would not see."""
    found: list[str] = []
    for publication in facts["publications"]:
        name = publication["name"]
        if name not in PUBLICATIONS_ALLOWED:
            found.append(f"publication {name}: not on the allowed list [S5]")
        if publication["all_tables"]:
            found.append(f"publication {name}: publishes all tables [S5]")
        found += [
            f"publication {name}: publishes {table} [S5]"
            for table in publication["tables"]
            if table.split(".")[0] in OUR_SCHEMAS
        ]
        found += [
            f"publication {name}: publishes schema {schema} [S5]"
            for schema in publication["schemas"]
            if schema in OUR_SCHEMAS
        ]
    return found


def membership_findings(facts: Facts) -> list[str]:
    """S9. `grant authenticated to anon` gives `anon` everything `authenticated` has."""
    return [
        f"{member} is a member of {role}: not on the pinned list [S9]"
        for role, member in sorted(map(tuple, facts["memberships"]))
        if (role, member) not in MEMBERSHIPS_ALLOWED
    ]


# --- queue rule Q -------------------------------------------------------------------


def queue_findings(facts: Facts, queue_target: QueueTarget) -> list[str]:
    found: list[str] = []
    tables = {
        qualified(r)
        for r in facts["relations"]
        if r["schema"] == "procrastinate" and r["kind"] != "S"
    }
    if tables != QUEUE_TABLES:
        found.append(
            f"procrastinate holds {sorted(tables)}, expected exactly "
            f"{sorted(QUEUE_TABLES)} [Q]"
        )
    for rel in facts["relations"]:
        if qualified(rel) not in QUEUE_TABLES:
            continue
        if rel["business_id"] is not None:
            found.append(f"{qualified(rel)}: a queue table has business_id [Q]")
        for role, privilege in rel["queue_forbidden"]:
            found.append(f"{qualified(rel)}: {role} holds {privilege} [Q]")
    found += [
        f"{violation} [Q]"
        for entry in facts["queue_acl"]
        if (violation := acl_violation(queue_target, *entry)) is not None
    ]
    return found


# --- the inventory --------------------------------------------------------------------


@dataclass(frozen=True)
class Inventory:
    target_name: str
    facts: Facts
    classified: Classified
    tolerated: list[str]
    tolerance_findings: list[str]

    def findings(self, registry: Mapping[str, frozenset[str]]) -> list[str]:
        return [
            *self.classification_findings(),
            *self.tenant_rule_findings(),
            *self.registry_findings(registry),
            *function_findings(self.facts),
            *self.queue_rule_findings(),
            *self.environment_findings(),
        ]

    def classification_findings(self) -> list[str]:
        return [
            *self.tolerance_findings,
            *schema_findings(self.facts),
            *managed_findings(self.facts, self.target_name),
            *self.classified.findings,
        ]

    def tenant_rule_findings(self) -> list[str]:
        return [
            *[f for rel in self.classified.tenant for f in tenant_findings(rel)],
            *rule_findings(self.facts),
            *sequence_findings(self.classified),
        ]

    def environment_findings(self) -> list[str]:
        """Schema ACLs, publications and role memberships: not about one table."""
        return [
            *schema_acl_findings(self.facts),
            *publication_findings(self.facts),
            *membership_findings(self.facts),
        ]

    def registry_findings(self, registry: Mapping[str, frozenset[str]]) -> list[str]:
        names = {qualified(r) for r in self.classified.tenant}
        return registry_findings(names, registry, self.target_name)

    def queue_rule_findings(self) -> list[str]:
        return queue_findings(self.facts, queue_target())

    def report(self) -> str:
        lines = [f"tenant isolation inventory on {self.target_name}:"]
        for rel in self.classified.tenant:
            key = (
                f"root, {TENANT_ROOT_KEY}"
                if qualified(rel) == TENANT_ROOT
                else "business_id"
            )
            lines.append(f"  tenant: {qualified(rel)} ({key})")
        lines += [f"  queue: {qualified(r)}" for r in self.classified.queue]
        if self.target_name == "real":
            lines.append(
                f"  tolerated aibos_jobs_test_* schemas: {len(self.tolerated)}"
            )
            lines += [f"    {name}" for name in self.tolerated]
        return "\n".join(lines)


def queue_target() -> QueueTarget:
    # `acl_violation` reads only the two role names.
    return QueueTarget(
        "harness", "procrastinate", "aibos_queue", "aibos_api", load_settings()
    )


def inventory_from(target_name: str, facts: Facts) -> Inventory:
    kept, tolerated, findings = split_tolerated(facts, target_name)
    return Inventory(target_name, kept, classify(kept), tolerated, findings)


def take_inventory(target: Target, plant: str = "") -> Inventory:
    return inventory_from(target.name, load_facts(target.database, plant))


# --- tests: the self-check on both targets -------------------------------------------


def test_the_schema_self_check_finds_nothing(
    target: Target, registry_names: dict[str, frozenset[str]]
) -> None:
    inventory = take_inventory(target)
    print(inventory.report())
    assert inventory.findings(registry_names) == []
    # The tenant tables are whatever the registry says (a new tenant table needs only
    # its registry entry). The queue set is a literal: a new queue table is a change to
    # rule Q.
    registered = {
        t for t, absent in registry_names.items() if target.name not in absent
    }
    assert {qualified(r) for r in inventory.classified.tenant} == registered
    assert {qualified(r) for r in inventory.classified.queue} == QUEUE_TABLES
    assert DROPPED_SCHEMA not in {s["name"] for s in inventory.facts["schemas"]}


def test_every_relation_in_our_schemas_is_classified(target: Target) -> None:
    inventory = take_inventory(target)
    assert inventory.classification_findings() == []


def test_every_tenant_table_follows_the_tenant_rules(target: Target) -> None:
    inventory = take_inventory(target)
    assert inventory.classified.tenant, "no tenant table found: the classifier is blind"
    assert inventory.tenant_rule_findings() == []


def test_every_tenant_table_has_an_isolation_case(
    target: Target, registry_names: dict[str, frozenset[str]]
) -> None:
    inventory = take_inventory(target)
    assert inventory.registry_findings(registry_names) == []


@pytest.mark.parametrize(
    ("env", "absent_on"),
    [
        ({}, frozenset({"real"})),
        ({"CI": "false"}, frozenset({"real"})),
        ({"REQUIRE_AUDIT_SCHEMA": "0"}, frozenset({"real"})),
        ({"CI": "true"}, frozenset()),
        ({"REQUIRE_AUDIT_SCHEMA": "1"}, frozenset()),
        ({"REQUIRE_AUDIT_SCHEMA": "yes"}, frozenset()),
    ],
)
def test_the_audit_entry_is_absent_on_real_only_where_the_table_may_be_missing(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], absent_on: frozenset[str]
) -> None:
    # T010 review Q6: the line that turns a missing `audit_events` into a FAILURE under
    # CI and in the merge window is read when `conftest.py` loads. This loads a second
    # copy of it under each environment (a conftest cannot be imported by name: the
    # directory has a hyphen) and reads the registry entry. Without this, making
    # `absent_on` a constant `{"real"}` would hide the table behind a tolerated skip.
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_AUDIT_SCHEMA", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    path = Path(__file__).with_name("conftest.py")
    spec = importlib.util.spec_from_file_location("t010_registry_probe", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (entry,) = [e for e in module.REGISTRY if e.table == "public.audit_events"]
    assert entry.absent_on == absent_on


def test_the_registry_check_reports_a_missing_and_a_stale_entry() -> None:
    names = {"public.businesses", "public.business_members"}
    absent: frozenset[str] = frozenset()
    full = {name: absent for name in names}
    assert registry_findings(names, full, "throwaway") == []
    without_members = {"public.businesses": absent}
    assert registry_findings(names, without_members, "throwaway") == [
        "public.business_members: no isolation case in the registry [T7]"
    ]
    extra = {**full, "public.nothing_here": absent}
    assert registry_findings(names, extra, "throwaway") == [
        "public.nothing_here: stale registry entry, no such tenant table [T7]"
    ]
    # An entry marked absent from one target is stale only on the others.
    marked = {**full, "public.nothing_here": frozenset({"real"})}
    assert registry_findings(names, marked, "real") == []
    assert len(registry_findings(names, marked, "throwaway")) == 1


def test_the_definer_functions_are_exactly_the_two_expected(target: Target) -> None:
    facts = take_inventory(target).facts
    definers = sorted(f["sig"] for f in facts["functions"] if f["definer"])
    assert definers == sorted(DEFINERS)
    assert [f for f in function_findings(facts) if "[F1]" in f or "[F2]" in f] == []


def test_public_and_private_hold_no_other_function(target: Target) -> None:
    facts = take_inventory(target).facts
    found = {(f["schema"], f["sig"]) for f in facts["functions"]}
    assert not [s for s, _ in found if s == "public"]
    assert {sig for s, sig in found if s == "private"} == {
        "private.is_business_member(uuid)"
    }
    assert [f for f in function_findings(facts) if "[F3]" in f] == []


def test_the_queue_schema_is_not_tenant_data_and_its_acls_match_t019(
    target: Target,
) -> None:
    inventory = take_inventory(target)
    assert {qualified(r) for r in inventory.classified.queue} == QUEUE_TABLES
    assert inventory.queue_rule_findings() == []
    # Not vacuous: the ACL query saw the real grants of the queue roles.
    grantees = {entry[2] for entry in inventory.facts["queue_acl"]}
    assert {"aibos_queue", "aibos_api"} <= grantees


def test_no_role_setting_for_aibos_api_or_aibos_queue() -> None:
    assert role_setting_rows(SETTING_ROLES) == []


def test_a_persistent_role_setting_is_reported() -> None:
    name = f"t009s_{RUN}_{secrets.token_hex(3)}"
    try:
        psql("postgres", f"create role {name} nologin")
        psql("postgres", f"alter role {name} set statement_timeout = '1s'")
        rows = role_setting_rows((*SETTING_ROLES, name))
        assert [r.split("|")[0] for r in rows] == [name]
    finally:
        psql("postgres", f"drop role if exists {name}")
    assert psql(
        "postgres", f"select count(*) from pg_roles where rolname = '{name}'"
    ) == ["0"]


# --- the real-target tolerance (Q7) --------------------------------------------------


def real_inventory(plant: str = "") -> Inventory:
    return inventory_from("real", load_facts("postgres", plant))


def test_real_target_tolerates_only_the_named_throwaway_schemas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CI", raising=False)
    baseline = real_inventory()
    good = f"aibos_jobs_test_{uuid.uuid4().hex}"
    loose = (
        f"create schema {good}; create table {good}.t033_writes "
        "(business_id uuid not null, note text);"
    )
    tolerated = real_inventory(loose)
    assert good in tolerated.tolerated
    assert tolerated.classification_findings() == baseline.classification_findings()
    assert tolerated.tenant_rule_findings() == baseline.tenant_rule_findings()
    print(f"tolerated: {tolerated.tolerated}")
    wrong = real_inventory("create schema aibos_jobs_test_x;")
    assert [f for f in wrong.classification_findings() if "aibos_jobs_test_x" in f]
    monkeypatch.setenv("CI", "true")
    in_ci = real_inventory(loose)
    assert [f for f in in_ci.classification_findings() if good in f]


def test_a_postgres_owned_auth_object_is_a_finding_on_real_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The stub objects of the throwaway `auth` schema are allowed there. On `real`
    # they belong to supabase_auth_admin, so a postgres-owned one (`auth.uid()`
    # replaced, say) is a finding. `postgres` cannot create in the real `auth` schema,
    # so that half uses doctored facts; the SQL half plants a postgres-owned function
    # in `extensions` (rolled back). The real `auth.users` owner is never altered.
    monkeypatch.delenv("CI", raising=False)
    plant = (
        "create function extensions.t009_f() returns int language sql as 'select 1';"
    )
    found = real_inventory(plant).classification_findings()
    assert [f for f in found if "extensions.t009_f(): owned by postgres" in f]
    facts = load_facts("postgres")
    facts["functions"].append(
        {
            "schema": "auth",
            "name": "uid",
            "sig": "auth.uid()",
            "owner": "postgres",
            "definer": False,
            "config": [],
            "acl": [],
        }
    )
    on_real = inventory_from("real", facts).classification_findings()
    on_throwaway = inventory_from("throwaway", facts).classification_findings()
    assert [f for f in on_real if "auth.uid(): owned by postgres" in f]
    assert not [f for f in on_throwaway if "auth.uid()" in f]


# The Supabase CLI's platform binary as pnpm installs it (one per platform; CI has the
# linux one, a Mac the darwin one).
CLI_BINARIES = (
    "node_modules/.pnpm/@supabase+cli-*/node_modules/@supabase/cli-*/bin/supabase"
)
CLI_CREATES = re.compile(rb"CREATE TABLE IF NOT EXISTS (supabase_migrations\.[a-z_]+)")


def test_the_cli_owned_allowlist_matches_the_installed_cli() -> None:
    # The S1 allowlist for `supabase_migrations` is exactly what the installed CLI
    # creates there, read from the binary itself. A CLI upgrade that adds a table fails
    # here on every machine, not only on a fresh stack (T009: CI's fresh stack had
    # `seed_files`, the laptop's older volume did not). Fails, never skips, when the
    # binary is missing.
    root = Path(__file__).resolve().parents[2]
    binaries = sorted(root.glob(CLI_BINARIES))
    assert binaries, f"no Supabase CLI binary at {CLI_BINARIES}; run make setup"
    for binary in binaries:
        created = {m.decode() for m in CLI_CREATES.findall(binary.read_bytes())}
        assert created == CLI_MIGRATION_TABLES, (
            f"{binary.relative_to(root)} creates {sorted(created)} in "
            f"supabase_migrations; the allowlist is {sorted(CLI_MIGRATION_TABLES)}"
        )


def test_a_postgres_owned_table_beside_the_cli_tables_is_a_finding() -> None:
    # The allowlist is by name, not the whole schema: a third postgres-owned table in
    # `supabase_migrations` is a finding (rolled back).
    plant = "create table supabase_migrations.t009_t (x int);"
    found = real_inventory(plant).classification_findings()
    assert [f for f in found if "supabase_migrations.t009_t: owned by postgres" in f]


def test_the_throwaway_target_tolerates_nothing(
    monkeypatch: pytest.MonkeyPatch, throwaway_db: str
) -> None:
    monkeypatch.delenv("CI", raising=False)
    name = f"aibos_jobs_test_{uuid.uuid4().hex}"
    found = inventory_from(
        "throwaway", load_facts(throwaway_db, f"create schema {name};")
    )
    assert [f for f in found.classification_findings() if name in f]


# --- mutations: each rule can fail (throwaway only, rolled back) ---------------------

BASE_TABLE = (
    "create table public.t009_t (business_id uuid not null "
    "references public.businesses (id) on delete cascade, note text);"
    "create index t009_t_b on public.t009_t (business_id);"
    "alter table public.t009_t enable row level security;"
    "alter table public.t009_t force row level security;"
)
POLICY_SELECT = (
    "create policy t009_p on public.business_members "
    "for select to {to} using ({using});"
)
TRIGGER_FUNCTION = (
    "create function private.t009_trg() returns trigger language plpgsql "
    "as $$ begin return new; end $$;"
)


def definer_function(schema: str) -> str:
    return (
        f"create function {schema}.t009_d() returns int language sql security definer "
        "set search_path = '' as 'select 1';"
    )


PLANTS: dict[str, tuple[str, str]] = {
    # id: (plant SQL, a text every expected finding must contain)
    "an unlisted table": (
        "create table public.t009_loose (x int);",
        "public.t009_loose: unclassified",
    ),
    "rls off": (
        (
            "create table public.t009_t (business_id uuid not null references "
            "public.businesses (id)); create index on public.t009_t (business_id);"
        ),
        "public.t009_t: row-level security is off [T1]",
    ),
    "force off": (
        BASE_TABLE.replace("alter table public.t009_t force row level security;", ""),
        "public.t009_t: FORCE ROW LEVEL SECURITY is off [T1]",
    ),
    "business_id nullable": (
        BASE_TABLE.replace("business_id uuid not null", "business_id uuid"),
        "public.t009_t: business_id is not `uuid not null` [T3]",
    ),
    "no foreign key": (
        BASE_TABLE.replace(" references public.businesses (id) on delete cascade", ""),
        "public.t009_t: no single-column foreign key",
    ),
    "no index": (
        BASE_TABLE.replace("create index t009_t_b on public.t009_t (business_id);", ""),
        "public.t009_t: no key or index starts with business_id [T3]",
    ),
    "owner changed": (
        (
            "create role {owner} nologin; grant {owner} to postgres; "
            "grant create on schema public to {owner}; "
            "alter table public.business_members owner to {owner};"
        ),
        "public.business_members: owner is {owner}, not postgres [T2]",
    ),
    "grant to anon": (
        "grant select on public.business_members to anon;",
        "public.business_members: anon holds SELECT [T4]",
    ),
    "grant to public": (
        "grant select on public.business_members to public;",
        "public.business_members: PUBLIC holds SELECT [T4]",
    ),
    "authenticated truncate": (
        "grant truncate on public.business_members to authenticated;",
        "public.business_members: authenticated holds TRUNCATE, which skips RLS [T4]",
    ),
    "column grant": (
        "grant update (role) on public.business_members to authenticated;",
        "public.business_members: column-level grants on role [T4]",
    ),
    "policy to public": (
        POLICY_SELECT.format(to="public", using="user_id = (select auth.uid())"),
        "public.business_members: policy t009_p applies to ['public']",
    ),
    "bare auth.uid()": (
        POLICY_SELECT.format(to="authenticated", using="user_id = auth.uid()"),
        (
            "public.business_members: policy t009_p calls auth.uid() outside "
            "(select auth.uid()) [T5]"
        ),
    ),
    "email policy": (
        POLICY_SELECT.format(
            to="authenticated", using="(select auth.jwt() ->> 'email') = 'x'"
        ),
        "public.business_members: policy t009_p authorizes on email or phone [T5]",
    ),
    "using true": (
        POLICY_SELECT.format(to="authenticated", using="true"),
        "public.business_members: policy t009_p is the literal true [T5]",
    ),
    "trigger": (
        TRIGGER_FUNCTION + "create trigger t009_trg before update on "
        "public.business_members for each row execute function private.t009_trg();",
        "public.business_members: has user trigger(s) t009_trg [T6]",
    ),
    "view in public": (
        "create view public.t009_v as select 1 as x;",
        "public.t009_v: relation kind 'v'",
    ),
    "second definer in private": (
        definer_function("private"),
        (
            "private.t009_d(): SECURITY DEFINER function that is not on the allowed "
            "list [F1]"
        ),
    ),
    "definer in a managed schema": (
        definer_function("auth"),
        "auth.t009_d(): SECURITY DEFINER function that is not on the allowed list [F1]",
    ),
    "search_path reset": (
        "alter function private.is_business_member(uuid) reset search_path;",
        "private.is_business_member(uuid): search_path is []",
    ),
    "execute to anon": (
        "grant execute on function private.is_business_member(uuid) to anon;",
        "private.is_business_member(uuid): ACL is",
    ),
    "function in public": (
        "create function public.t009_f() returns int language sql as 'select 1';",
        "public.t009_f(): public holds no function [F3]",
    ),
    "fifth queue table": (
        "create table procrastinate.t009_x (id int);",
        "procrastinate holds",
    ),
    "usage on procrastinate": (
        "grant usage on schema procrastinate to authenticated;",
        "authenticated holds USAGE on schema procrastinate [Q]",
    ),
    "queue table with business_id": (
        "alter table procrastinate.procrastinate_workers add column business_id uuid;",
        "procrastinate.procrastinate_workers: a queue table has business_id [Q]",
    ),
    "grant on a queue table": (
        "grant select on procrastinate.procrastinate_jobs to anon;",
        "procrastinate.procrastinate_jobs: anon holds SELECT [Q]",
    ),
    "unknown schema": ("create schema t009_unknown;", "unknown schema t009_unknown"),
    "business_id in a managed schema": (
        "create table auth.t009_x (business_id uuid);",
        "auth.t009_x: has a business_id column in a schema that is not ours",
    ),
    # --- the fix pass: one case for every rule that had none, and the new rules ---
    "owner of the definer changed": (
        (
            "create role {owner} nologin; grant {owner} to postgres; "
            "grant create on schema private to {owner}; "
            "alter function private.is_business_member(uuid) owner to {owner};"
        ),
        "private.is_business_member(uuid): owner is {owner} [F2]",
    ),
    "definer made invoker": (
        "alter function private.is_business_member(uuid) security invoker;",
        (
            "private.is_business_member(uuid): the expected SECURITY DEFINER "
            "function is missing [F1]"
        ),
    ),
    "usage on private to anon": (
        "grant usage on schema private to anon;",
        "schema private: ACL is",
    ),
    "relation in private": (
        "create table private.t009_r (x int);",
        "private.t009_r: private holds no relation [F3]",
    ),
    "invoker function in private": (
        "create function private.t009_f() returns int language sql as 'select 1';",
        "private.t009_f(): private holds only is_business_member [F3]",
    ),
    "business_id of the wrong type": (
        (
            "create table public.t009_t (business_id text not null); "
            "create index on public.t009_t (business_id); "
            "alter table public.t009_t enable row level security; "
            "alter table public.t009_t force row level security;"
        ),
        "public.t009_t: business_id is not `uuid not null` [T3]",
    ),
    "authenticated can act as the owner": (
        (
            "grant create on schema public to authenticated; "
            "alter table public.business_members owner to authenticated;"
        ),
        (
            "public.business_members: aibos_api, authenticated, authenticator can "
            "act as its owner [T2]"
        ),
    ),
    "root primary key moved off id": (
        (
            "alter table public.businesses drop constraint businesses_pkey cascade; "
            "alter table public.businesses add primary key (name);"
        ),
        "public.businesses: `id uuid` is not its primary key [T3]",
    ),
    "grant option on a table": (
        ("grant select on public.business_members to authenticated with grant option;"),
        "public.business_members: authenticated holds SELECT WITH GRANT OPTION [T4]",
    ),
    "grant option on the definer": (
        (
            "grant execute on function private.is_business_member(uuid) "
            "to authenticated with grant option;"
        ),
        (
            "private.is_business_member(uuid): authenticated holds EXECUTE "
            "WITH GRANT OPTION [F2]"
        ),
    ),
    "rewrite rule on a tenant table": (
        (
            "create rule t009_r as on insert to public.business_members "
            "do also notify t009;"
        ),
        "public.business_members: has rewrite rule(s) t009_r [T6]",
    ),
    "create on public to authenticated": (
        "grant create on schema public to authenticated;",
        "schema public: authenticated holds CREATE [S4]",
    ),
    "view in a managed schema": (
        (
            "create schema extensions; "
            "create view extensions.t009_v as select id from auth.users;"
        ),
        "extensions.t009_v: owned by postgres in a Supabase-managed schema [S1]",
    ),
    "table in a managed schema": (
        "create table auth.t009_x (tenant uuid);",
        "auth.t009_x: owned by postgres in a Supabase-managed schema [S1]",
    ),
    "function in a managed schema": (
        "create function auth.t009_f() returns int language sql as 'select 1';",
        "auth.t009_f(): owned by postgres in a Supabase-managed schema [S1]",
    ),
    "sequence granted to anon": (
        "create sequence public.t009_s; grant usage on sequence public.t009_s to anon;",
        "public.t009_s: anon holds USAGE on a sequence [S5]",
    ),
    "publication of a tenant table": (
        "create publication supabase_realtime for table public.business_members;",
        "publication supabase_realtime: publishes public.business_members [S5]",
    ),
    "publication that is not allowed": (
        "create publication t009_pub;",
        "publication t009_pub: not on the allowed list [S5]",
    ),
    "the dropped probe schema comes back": (
        f"create schema {DROPPED_SCHEMA};",
        f"unknown schema {DROPPED_SCHEMA}",
    ),
    "root: INSERT on id": (
        "grant insert (id) on public.businesses to authenticated;",
        "public.businesses: authenticated holds INSERT on column id, which the server",
    ),
    "root: table-level INSERT": (
        "grant insert on public.businesses to authenticated;",
        "public.businesses: authenticated holds table-level INSERT, which includes id",
    ),
    "root: SELECT on a column to anon": (
        "grant select (name) on public.businesses to anon;",
        "public.businesses: anon holds SELECT on column name [T4r]",
    ),
    "root: UPDATE on a column": (
        "grant update (name) on public.businesses to authenticated;",
        "public.businesses: authenticated holds UPDATE on column name [T4r]",
    ),
    "root: INSERT with grant option": (
        "grant insert (name) on public.businesses to authenticated with grant option;",
        (
            "public.businesses: authenticated holds INSERT on column name "
            "WITH GRANT OPTION [T4r]"
        ),
    ),
    "root: INSERT set drifts": (
        "revoke insert (category) on public.businesses from authenticated;",
        "public.businesses: authenticated's column-level INSERT set drifted",
    ),
    "audit: INSERT on id": (
        "grant insert (id) on public.audit_events to authenticated;",
        (
            "public.audit_events: authenticated holds INSERT on column id, "
            "which the server"
        ),
    ),
    "audit: INSERT on actor_user_id": (
        "grant insert (actor_user_id) on public.audit_events to authenticated;",
        (
            "public.audit_events: authenticated holds INSERT on column "
            "actor_user_id, which the server makes [T4r]"
        ),
    ),
    "audit: table-level INSERT": (
        "grant insert on public.audit_events to authenticated;",
        (
            "public.audit_events: authenticated holds table-level INSERT, "
            "which includes id"
        ),
    ),
    "audit: UPDATE on a column": (
        "grant update (payload) on public.audit_events to authenticated;",
        "public.audit_events: authenticated holds UPDATE on column payload [T4r]",
    ),
    "audit: INSERT set drifts": (
        "revoke insert (payload) on public.audit_events from authenticated;",
        "public.audit_events: authenticated's column-level INSERT set drifted",
    ),
    "audit: INSERT with grant option": (
        (
            "grant insert (payload) on public.audit_events to authenticated "
            "with grant option;"
        ),
        (
            "public.audit_events: authenticated holds INSERT on column payload "
            "WITH GRANT OPTION [T4r]"
        ),
    ),
    "membership between api roles": (
        "grant authenticated to anon;",
        "anon is a member of authenticated: not on the pinned list [S9]",
    ),
}


@pytest.fixture(scope="module")
def baseline_facts(throwaway_db: str) -> Facts:
    return load_facts(throwaway_db)


@pytest.mark.parametrize("plant", sorted(PLANTS))
def test_each_planted_violation_is_found(
    plant: str,
    throwaway_db: str,
    baseline_facts: Facts,
    registry_names: dict[str, frozenset[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CI", raising=False)
    owner = f"t009o_{RUN}_{secrets.token_hex(3)}"
    sql, expected = (text.replace("{owner}", owner) for text in PLANTS[plant])
    inventory = inventory_from("throwaway", load_facts(throwaway_db, sql))
    found = inventory.findings(registry_names)
    assert any(expected in finding for finding in found), (expected, found)


def test_the_plants_left_nothing_behind(
    throwaway_db: str,
    baseline_facts: Facts,
    registry_names: dict[str, frozenset[str]],
) -> None:
    # The plants are rolled-back transactions: the inventory is what it was before the
    # first one ran (`baseline_facts` is read before any plant of this module), and
    # nothing this run created is left. Vacuous when run alone, exact after the plants.
    after = load_facts(throwaway_db)
    assert after == baseline_facts
    assert inventory_from("throwaway", after).findings(registry_names) == []
    roles = psql(
        "postgres", f"select rolname from pg_roles where rolname ~ '^t009[os]_{RUN}_'"
    )
    assert roles == []
    schemas = psql(
        throwaway_db, "select nspname from pg_namespace where nspname ~ '^t009'"
    )
    assert schemas == []
    # Databases the fixture builds are `t009_<seconds>_<hex>` (T052): this run's, a
    # concurrent run's in another worktree, a killed run's under an hour old. None of
    # them is a plant's. Only a database that does not look like one of those is a leak.
    fixture_name = name_pattern("t009_")
    leaked = [
        name
        for name in psql(
            "postgres", "select datname from pg_database where datname ~ '^t009'"
        )
        if not fixture_name.match(name)
    ]
    assert leaked == []
    assert throwaway_db in psql("postgres", "select datname from pg_database")
