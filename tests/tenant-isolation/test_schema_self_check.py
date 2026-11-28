"""The schema self-check (T009): the catalog read as `postgres`, turned into findings.

The harness fails closed. Every schema, relation and function in the database must be
accounted for; anything that is not is a finding, and the stage fails. Rules (see
`docs/process/testing.md`, "Tenant-isolation harness"):

- Schemas: ours, Supabase's (pinned list), or a finding.
- Relations: tenant (has `business_id`, or is the root `public.businesses`), queue (the
  four `procrastinate` tables, guarded by the queue allowlist), test-only (`rls_probe`,
  dropped by T052), or a finding. Views, materialized views, partitioned and foreign
  tables are always a finding: a view runs with its owner's rights unless it is
  `security_invoker`, so the first task that needs one teaches the harness the rule.
- T1-T6 for every tenant table, F1-F3 for functions, Q for the queue, R for roles.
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
import json
import re
import secrets
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import pytest
from aibos_api.core.settings import load_settings

from tests.integration.test_businesses import (
    Target,
    flag_is_on,
    psql,
    run_psql,
    sql_literal,
)
from tests.integration.test_queue_schema import ACL_SQL, acl_violation
from tests.integration.test_queue_schema import Target as QueueTarget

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
OUR_SCHEMAS = frozenset({"public", "private", "procrastinate", "rls_probe"})
TENANT_ROOT = "public.businesses"
TENANT_ROOT_KEY = "id"
QUEUE_TABLES = frozenset(
    f"procrastinate.procrastinate_{name}"
    for name in ("jobs", "events", "periodic_defers", "workers")
)
TEST_ONLY = {"rls_probe.notes": "test-only, dropped by T052"}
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


def schema_filter(alias: str) -> str:
    return (
        f"{alias}.nspname !~ '{SYSTEM_SCHEMA}' "
        f"and {alias}.nspname <> 'information_schema'"
    )


def managed_sql() -> str:
    return "array[" + ", ".join(sql_literal(s) for s in sorted(SUPABASE_MANAGED)) + "]"


def grantee_sql(column: str) -> str:
    return f"case when {column} = 0 then 'PUBLIC' else {column}::regrole::text end"


def acl_sql(acl: str, kind: str, owner: str) -> str:
    """The ACL entries as [[grantee, privilege]], with a NULL ACL read as Postgres's
    default (`acldefault`): PUBLIC may execute a function nobody has granted on."""
    return (
        "(select coalesce(jsonb_agg(jsonb_build_array("
        f"{grantee_sql('a.grantee')}, a.privilege_type) "
        "order by a.grantee, a.privilege_type), '[]'::jsonb) "
        f"from aclexplode(coalesce({acl}, acldefault('{kind}'::\"char\", {owner}))) a)"
    )


API_ROLES_ARRAY = "array[" + ", ".join(sql_literal(r) for r in API_REACHABLE) + "]"
QUEUE_FORBIDDEN_ARRAY = (
    "array[" + ", ".join(sql_literal(r) for r in QUEUE_FORBIDDEN_ROLES) + "]"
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
      'acl', {acl_sql("n.nspacl", "n", "n.nspowner")}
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
        'acl', {acl_sql("c.relacl", "r", "c.relowner")},
        'column_acl', (
          select coalesce(jsonb_agg(t.attname order by t.attname), '[]'::jsonb)
          from pg_attribute t where t.attrelid = c.oid and t.attacl is not null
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
      where c.relkind in ('r', 'p', 'v', 'm', 'f') and {schema_filter("n")}
        and (n.nspname <> all({managed_sql()}) or {BUSINESS_ID_ATTNUM} is not null)
    ) q
  ),
  'functions', (
    select coalesce(jsonb_agg(jsonb_build_object(
      'schema', n.nspname, 'name', p.proname,
      'sig', n.nspname || '.' || p.proname
        || '(' || oidvectortypes(p.proargtypes) || ')',
      'owner', p.proowner::regrole::text, 'definer', p.prosecdef,
      'config', coalesce(to_jsonb(p.proconfig), '[]'::jsonb),
      'acl', {acl_sql("p.proacl", "f", "p.proowner")}
    ) order by n.nspname, p.proname, oidvectortypes(p.proargtypes)), '[]'::jsonb)
    from pg_proc p join pg_namespace n on n.oid = p.pronamespace
    where {schema_filter("n")}
      and (n.nspname <> all({managed_sql()})
           or (p.prosecdef and p.proowner = 'postgres'::regrole))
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
    test_only: list[dict[str, Any]]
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


def classify(facts: Facts) -> Classified:
    tenant: list[dict[str, Any]] = []
    queue: list[dict[str, Any]] = []
    test_only: list[dict[str, Any]] = []
    findings: list[str] = []
    for rel in facts["relations"]:
        name = qualified(rel)
        if rel["schema"] in SUPABASE_MANAGED:
            findings.append(
                f"{name}: has a business_id column in a schema that is not ours"
            )
        elif rel["kind"] != "r":
            findings.append(
                f"{name}: relation kind {rel['kind']!r} (view, materialized view, "
                "partitioned or foreign table) is not supported by the harness yet"
            )
        elif name in QUEUE_TABLES:
            queue.append(rel)
        elif name in TEST_ONLY:
            test_only.append(rel)
        elif rel["business_id"] is not None or name == TENANT_ROOT:
            tenant.append(rel)
        else:
            findings.append(
                f"{name}: unclassified relation (no business_id, and not listed as "
                "queue or test-only)"
            )
    return Classified(tenant, queue, test_only, findings)


# --- tenant rules T1 to T6 ----------------------------------------------------------

AUTH_UID = re.compile(r"auth\.uid\(\)")
WRAPPED_UID = "( SELECT auth.uid() AS uid)"


def is_literal_true(clause: str | None) -> bool:
    return clause is not None and re.sub(r"[\s()]", "", clause).lower() == "true"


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
    for grantee, privilege in rel["acl"]:
        if grantee == rel["owner"] or grantee == OWNER:
            continue
        if grantee != "authenticated":
            found.append(f"{name}: {grantee} holds {privilege} [T4]")
        elif privilege not in USER_PRIVILEGES:
            found.append(
                f"{name}: authenticated holds {privilege}, which skips RLS [T4]"
            )
    if rel["column_acl"]:
        found.append(
            f"{name}: column-level grants on {', '.join(rel['column_acl'])} [T4]"
        )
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
    # F1
    definers = {f["sig"] for f in functions if f["definer"]}
    found += [
        f"{sig}: SECURITY DEFINER function that is not on the allowed list [F1]"
        for sig in sorted(definers - set(DEFINERS))
    ]
    found += [
        f"{sig}: the expected SECURITY DEFINER function is missing [F1]"
        for sig in sorted(set(DEFINERS) - definers)
    ]
    # F2
    for function in functions:
        sig = function["sig"]
        if sig not in DEFINERS:
            continue
        if function["schema"] == "public":
            found.append(f"{sig}: is in public [F2]")
        if function["config"] != ['search_path=""']:
            found.append(f'{sig}: search_path is {function["config"]}, not "" [F2]')
        if function["owner"] != OWNER:
            found.append(f"{sig}: owner is {function['owner']} [F2]")
        expected = {(OWNER, "EXECUTE"), (DEFINERS[sig], "EXECUTE")}
        entries = {tuple(e) for e in function["acl"]}
        if entries != expected:
            found.append(
                f"{sig}: ACL is {sorted(entries)}, expected {sorted(expected)} [F2]"
            )
    # F3
    for function in functions:
        schema, sig = function["schema"], function["sig"]
        if schema == "public":
            found.append(f"{sig}: public holds no function [F3]")
        elif schema == "private" and sig not in DEFINERS:
            found.append(f"{sig}: private holds only is_business_member [F3]")
        elif schema == "rls_probe":
            found.append(f"{sig}: rls_probe holds no function [F3]")
    for rel in facts["relations"]:
        if rel["schema"] == "private":
            found.append(f"{qualified(rel)}: private holds no relation [F3]")
    private = [s for s in facts["schemas"] if s["name"] == "private"]
    if private:
        entries = {tuple(e) for e in private[0]["acl"]}
        expected = {
            (OWNER, "USAGE"),
            (OWNER, "CREATE"),
            ("authenticated", "USAGE"),
        }
        if entries != expected:
            found.append(f"schema private: ACL is {sorted(entries)} [F3]")
    # functions elsewhere in procrastinate are covered by rule Q
    return found


# --- queue rule Q -------------------------------------------------------------------


def queue_findings(facts: Facts, queue_target: QueueTarget) -> list[str]:
    found: list[str] = []
    tables = {
        qualified(r) for r in facts["relations"] if r["schema"] == "procrastinate"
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


def probe_findings(facts: Facts) -> list[str]:
    """`rls_probe.notes` is exempt from the tenant rules until T052 drops it, but it
    must still have RLS and FORCE on and nothing for anon, service_role or PUBLIC."""
    found: list[str] = []
    for rel in facts["relations"]:
        name = qualified(rel)
        if name not in TEST_ONLY:
            continue
        if not (rel["rls"] and rel["force"]):
            found.append(f"{name}: {TEST_ONLY[name]}, but RLS and FORCE must be on [X]")
        found += [
            f"{name}: {grantee} holds {privilege} [X]"
            for grantee, privilege in rel["acl"]
            if grantee in ("anon", "service_role", "PUBLIC")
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
            *probe_findings(self.facts),
        ]

    def classification_findings(self) -> list[str]:
        return [
            *self.tolerance_findings,
            *schema_findings(self.facts),
            *self.classified.findings,
        ]

    def tenant_rule_findings(self) -> list[str]:
        return [f for rel in self.classified.tenant for f in tenant_findings(rel)]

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
        lines += [
            f"  test-only: {qualified(r)} ({TEST_ONLY[qualified(r)]})"
            for r in self.classified.test_only
        ]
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
    assert {qualified(r) for r in inventory.classified.tenant} == {
        "public.businesses",
        "public.business_members",
    }
    assert {qualified(r) for r in inventory.classified.queue} == QUEUE_TABLES
    assert {qualified(r) for r in inventory.classified.test_only} == {"rls_probe.notes"}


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
    name = f"t009s_{secrets.token_hex(6)}"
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
OWNER_ROLE = "t009o_{hex}"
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
    "rls_probe loses force": (
        "alter table rls_probe.notes no force row level security;",
        "rls_probe.notes: test-only, dropped by T052, but RLS and FORCE must be on [X]",
    ),
    "rls_probe granted to anon": (
        "grant select on rls_probe.notes to anon;",
        "rls_probe.notes: anon holds SELECT [X]",
    ),
}


@pytest.mark.parametrize("plant", sorted(PLANTS))
def test_each_planted_violation_is_found(
    plant: str,
    throwaway_db: str,
    registry_names: dict[str, frozenset[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CI", raising=False)
    owner = f"t009o_{secrets.token_hex(6)}"
    sql, expected = (text.replace("{owner}", owner) for text in PLANTS[plant])
    inventory = inventory_from("throwaway", load_facts(throwaway_db, sql))
    found = inventory.findings(registry_names)
    assert any(expected in finding for finding in found), (expected, found)


def test_the_plants_left_nothing_behind(
    throwaway_db: str, registry_names: dict[str, frozenset[str]]
) -> None:
    # Runs after the parametrized plants (file order): the catalog is clean again.
    after = inventory_from("throwaway", load_facts(throwaway_db))
    assert after.findings(registry_names) == []
    roles = psql(
        "postgres", "select rolname from pg_roles where rolname ~ '^t009[os]_'"
    )
    assert roles == []
    schemas = psql(
        throwaway_db, "select nspname from pg_namespace where nspname ~ '^t009'"
    )
    assert schemas == []


# --- rules on doctored facts (what a SQL plant cannot reach) --------------------------


def doctored(throwaway_db: str, change: Callable[[Facts], None]) -> list[str]:
    facts = copy.deepcopy(load_facts(throwaway_db))
    change(facts)
    inventory = inventory_from("throwaway", facts)
    return inventory.tenant_rule_findings()


def test_an_api_role_that_can_act_as_the_owner_is_found(throwaway_db: str) -> None:
    def change(facts: Facts) -> None:
        for rel in facts["relations"]:
            if qualified(rel) == "public.business_members":
                rel["owner_members"] = ["aibos_api"]

    found = doctored(throwaway_db, change)
    assert "public.business_members: aibos_api can act as its owner [T2]" in found


def test_the_root_without_a_uuid_primary_key_is_found(throwaway_db: str) -> None:
    def change(facts: Facts) -> None:
        for rel in facts["relations"]:
            if qualified(rel) == TENANT_ROOT:
                rel["id_is_uuid_pk"] = False

    assert "public.businesses: `id uuid` is not its primary key [T3]" in doctored(
        throwaway_db, change
    )
