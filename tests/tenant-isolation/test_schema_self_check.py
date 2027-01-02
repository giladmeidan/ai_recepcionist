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
- T4a and T5a (T101): `APPEND_ONLY` lists `audit_events`, `llm_calls`, `snapshots` and
  (T105) the five conversation and tool tables. A
  grant of UPDATE or DELETE to `authenticated` on one, and any UPDATE, DELETE or ALL
  policy on one, is a finding: their rows never change, and a trigger would not say so
  (T6 forbids one), so the privileges and the policies are what is read.
- T3b (T101 fix pass, review S1): every unique index of a tenant table, a primary key
  included, starts with `business_id`, so an id that exists in another business can
  never answer "taken" to a user. The one exception is derived, not listed: on a table
  of `COLUMN_GRANT_TABLES` an index on exactly one column the server makes (`id`),
  which a user cannot name (T052, T010, T104); the root's own key is such a column. The
  matrix fails, for its part, a table whose `id` a user may insert and that has no
  `id_insert`.
- T5 is positive for a user policy (T101): `authenticated`'s policies are the membership
  shape, `business_id IN (select m.business_id from business_members m where m.user_id =
  (select auth.uid()))`, or one of the few policies of `businesses`, `business_members`
  and `audit_events` that differ, pinned literally in `PINNED_POLICIES` together with
  their command (a `for all` policy of the same clauses is a finding), and those three
  tables hold exactly the user policies of `PINNED_POLICY_SETS`: another one is a
  finding even in the membership shape. Anything else, `using (1 = 1)`,
  `business_id is not null`, `<membership> or true`, is a finding.
- T7 (registry): every tenant table has an isolation case, every case has a table.
- F3 for the shared limits (T383): `private` may hold one relation, `limit_uses` (a
  hit or a held place: an id, a kind and a time; no `business_id`, so no tenant rule),
  owned by `postgres`, RLS forced, no policy, no grant; F1 and F2 pin its three
  definers to `authenticated` (`test_shared_limits.py` attacks them).
- T047, the job principal. A job policy is `to` exactly the job role (`aibos_job`; a
  throwaway name in the fixture's mode B) and exactly `<key> = (select
  private.job_business_id())`: T4 allows the job role only what `JOB_GRANTS` lists and
  requires it where T047 is applied, T5 checks the shape and forbids a user policy that
  names the helper or an `aibos.job_` setting (any role can set those), F3 and S4 pin
  the helper and `private`'s ACL, F2 the enqueue function's ACL, Q the job role's USAGE
  and EXECUTE in `procrastinate`, S9 the membership. `facts["job"]` says which role it
  is and whether the T047 objects are there (the helper exists), so `real` before the
  merge window passes without them.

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
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from aibos_api.core.settings import load_settings

from tests.integration.test_businesses import Target
from tests.integration.test_queue_schema import ACL_SQL, acl_violation
from tests.integration.test_queue_schema import Target as QueueTarget
from tests.support.migration_window import (
    T043_ABSENT,
    flag_is_on,
    t383_applied,
    worker_login_required,
)
from tests.support.throwaway_db import (
    JobPrincipal,
    RoleNames,
    name_pattern,
    psql,
    run_psql,
    sql_literal,
)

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
# T104: the same for `public.llm_calls`. The server makes `id` and `created_at`.
LLM_CALL_INSERT_COLUMNS = (
    "business_id",
    "cache_creation_tokens",
    "cache_read_tokens",
    "conversation_id",
    "cost_usd",
    "input_tokens",
    "latency_ms",
    "outcome",
    "output_tokens",
    "prompt_version",
    "provider",
    "provider_request_id",
    "purpose",
    "reported_model",
    "requested_model",
    "stop_reason",
)


class ColumnGrant(NamedTuple):
    """T4r for one table: the exact column-level INSERT set of `authenticated`, the
    columns the server makes, which it never holds, and the exact column-level UPDATE
    set (T303: settling a booking claim; empty for every other table). `insert` is None
    for a table keyed `(business_id, id)` whose INSERT is table-level (T318: a channel
    connection, whose id a user may name and whose UPDATE alone is column-level): then
    no column-level INSERT may exist."""

    insert: tuple[str, ...] | None
    server_made: tuple[str, ...]
    update: tuple[str, ...] = ()


# The only tables that may have column grants. A literal, so a new one is a reviewed
# edit of this file (T101 adds the Brain tables). Column grants anywhere else are a
# finding.
COLUMN_GRANT_TABLES: dict[str, ColumnGrant] = {
    TENANT_ROOT: ColumnGrant(ROOT_INSERT_COLUMNS, (TENANT_ROOT_KEY,)),
    "public.audit_events": ColumnGrant(
        AUDIT_INSERT_COLUMNS, ("id", "actor_user_id", "created_at")
    ),
    "public.llm_calls": ColumnGrant(LLM_CALL_INSERT_COLUMNS, ("id", "created_at")),
    # T303 review S1: a claim names its slot and key; its id, `created_at` (the lease's
    # start), the lease and the outcome are the server's on insert; settling sets the
    # outcome and may end the lease, and nothing else of it moves.
    "public.booking_claims": ColumnGrant(
        ("booking_key", "business_id", "ends_at", "starts_at"),
        ("id", "created_at", "lease_ends_at", "outcome", "settled_at"),
        ("lease_ends_at", "outcome", "settled_at"),
    ),
    # T452: the buyer's details name four columns and the business; the currency and the
    # timestamps are the server's. A user updates the four details and `updated_at`.
    "public.billing_accounts": ColumnGrant(
        ("address", "billing_email", "business_id", "legal_name", "tax_number"),
        ("created_at", "currency", "updated_at"),
        ("address", "billing_email", "legal_name", "tax_number", "updated_at"),
    ),
    # T321 (ADR-043): a block names its business, its contact and a reason; the id, the
    # time, the author and the source are the server's, and lifting a block fills the
    # two unblock columns of an open row, once. Nothing else of it ever changes.
    "public.contact_blocks": ColumnGrant(
        ("business_id", "contact_id", "reason"),
        ("id", "blocked_at", "blocked_by", "source"),
        ("unblocked_at", "unblocked_by"),
    ),
    # T347 (ADR-046): INSERT is table-level (the keys start with `business_id`; but see
    # the appointments, T353); an update never moves a row to another business, and an
    # appointment's customer, treatment and request key never change.
    "public.diary_settings": ColumnGrant(
        None,
        (),
        (
            "approval",
            "cancel_until_minutes",
            "customer_picks_staff",
            "gap_minutes",
            # T373: the gift of a regular customer.
            "gift_from",
            "gift_text",
            "gift_visits",
            "horizon_days",
            "min_notice_minutes",
            "mode",
            "paused_at",
            "questions",
            "step_minutes",
            "template",
            "updated_at",
            "waitlist",
        ),
    ),
    "public.diary_staff": ColumnGrant(
        None, (), ("employee_id", "is_active", "name", "updated_at")
    ),
    # T353: INSERT names its columns, so that no member says `by_receptionist` or
    # `customer_change` of a new row; a change at the desk clears `customer_change`.
    "public.diary_appointments": ColumnGrant(
        (
            "answers",
            "business_id",
            "created_at",
            "customer_name",
            "ends_at",
            "id",
            "phone",
            "request_key",
            "service_id",
            "service_name",
            "staff_id",
            "starts_at",
            "status",
            "updated_at",
        ),
        # T373: a new row never comes with a gift mark either.
        ("by_receptionist", "customer_change", "gift_given_at"),
        (
            "customer_change",
            "ends_at",
            "gift_given_at",
            "staff_id",
            "starts_at",
            "status",
            "updated_at",
        ),
    ),
    # T351: the draft's row never moves to another business.
    "public.diary_drafts": ColumnGrant(
        None, (), ("items", "reading", "state", "template", "updated_at")
    ),
    # T354: a copy's event id, appointment and business never change.
    "public.diary_copies": ColumnGrant(None, (), ("updated_at", "version")),
    # T394: what was asked for never changes; only a phone call is marked.
    "public.diary_waitlist": ColumnGrant(
        None, (), ("called_at", "called_times", "updated_at")
    ),
    # T318 (ADR-033): a user updates a connection's `status`, the card's four columns
    # and `updated_at`, never its provider, its account id or its business. Its INSERT
    # stays table-level (T315; the key is `(business_id, id)`, ADR-022).
    "public.channel_connections": ColumnGrant(
        None,
        (),
        (
            "display_phone_number",
            "last_check_code",
            "last_checked_at",
            "status",
            "updated_at",
            "verified_name",
        ),
    ),
}
# T101: tables whose rows never change. `authenticated` holds no UPDATE and no DELETE on
# them and no policy for either exists (T4a, T5a). A table joins this set on purpose.
APPEND_ONLY = frozenset(
    {
        "public.audit_events",
        "public.llm_calls",
        "public.snapshots",
        # T105: the conversation tables and the tool tables.
        "public.conversations",
        "public.conversation_events",
        "public.tool_invocations",
        "public.messages_taken",
        "public.handoffs",
        # T306: a simulation's runs and results.
        "public.simulation_runs",
        "public.simulation_results",
        # T301: what the booking and lead tools write.
        "public.bookings",
        "public.leads",
        # T203: the setup interview's turns (ADR-023 decision 1, brief decision 8).
        "public.onboarding_messages",
        # T206: the text of one page of an uploaded document.
        "public.documents",
        # T453: the usage ledger; a correction is a later row, never an edit.
        "public.usage_events",
        # T455: an adjustment is consumed by being listed in a statement, a closed
        # statement and its lines never change.
        "public.billing_adjustments",
        "public.billing_statements",
        "public.billing_statement_lines",
        # T309: a person's reply from the inbox and the resume of a paused chat; a chat
        # is paused while it has a handoff and no resume, so nothing is ever updated.
        "public.staff_replies",
        "public.conversation_resumes",
    }
)
# T5 for a user policy: every clause of a policy on a tenant table is this expression,
# as `pg_get_expr` prints it (whitespace squeezed), unless the policy is pinned below.
MEMBERSHIP = (
    "(business_id IN ( SELECT m.business_id FROM business_members m "
    "WHERE (m.user_id = ( SELECT auth.uid() AS uid))))"
)
# T303: the membership shape narrowed to an owner or an administrator, and that shape
# with the row's own user (a connect attempt names whoever wrote it).
ADMIN_MEMBERSHIP = (
    "(business_id IN ( SELECT m.business_id FROM business_members m WHERE ((m.user_id "
    "= ( SELECT auth.uid() AS uid)) AND (m.role = ANY (ARRAY['owner'::text, "
    "'administrator'::text])))))"
)
# T347: an owner, an administrator or an operator (who runs the desk).
DESK_MEMBERSHIP = ADMIN_MEMBERSHIP.replace(
    "'administrator'::text]", "'administrator'::text, 'operator'::text]"
)
ADMIN_SELF = f"((user_id = ( SELECT auth.uid() AS uid)) AND {ADMIN_MEMBERSHIP})"
# T303 review N1: a connection an owner or an administrator inserts names them.
ADMIN_CONNECTED_BY = (
    f"((connected_by = ( SELECT auth.uid() AS uid)) AND {ADMIN_MEMBERSHIP})"
)
# T306: a run an owner or an administrator inserts names them as its starter.
ADMIN_STARTED_BY = (
    f"((started_by = ( SELECT auth.uid() AS uid)) AND {ADMIN_MEMBERSHIP})"
)
# T309: a staff reply or a resume an owner or an administrator inserts names them.
ADMIN_AUTHOR = f"((author_id = ( SELECT auth.uid() AS uid)) AND {ADMIN_MEMBERSHIP})"
ADMIN_RESUMED_BY = (
    f"((resumed_by = ( SELECT auth.uid() AS uid)) AND {ADMIN_MEMBERSHIP})"
)
# T321: a block an owner or an administrator inserts names them as its author; lifting
# one is allowed on an open row only, by the caller, between the transaction's start and
# the clock.
ADMIN_BLOCKED_BY = (
    f"((blocked_by = ( SELECT auth.uid() AS uid)) AND {ADMIN_MEMBERSHIP})"
)
ADMIN_OPEN = f"((unblocked_at IS NULL) AND {ADMIN_MEMBERSHIP})"
ADMIN_UNBLOCK = (
    "((unblocked_by = ( SELECT auth.uid() AS uid)) AND (unblocked_at >= now()) AND "
    "(unblocked_at <= clock_timestamp()) AND "
    f"{ADMIN_MEMBERSHIP})"
)
# T321 (S3, the owner's Q1): a handoff on a WhatsApp chat pauses it, so a member inserts
# one there only as an owner or an administrator; on any other chat any member does.
HANDOFF_INSERT_CHECK = (
    f"({MEMBERSHIP} AND ((NOT (EXISTS ( SELECT 1 FROM conversations c WHERE "
    "((c.business_id = handoffs.business_id) AND (c.id = handoffs.conversation_id) AND "
    f"(c.channel = 'whatsapp'::text))))) OR {ADMIN_MEMBERSHIP}))"
)
# T347 (ADR-046): every member reads the diary (membership shape). An owner or an
# administrator writes the rules, the staff and the time off; an operator writes
# appointments too. No DELETE on settings, staff, appointments; no UPDATE on the rest.
type Policies = dict[str, tuple[str, str | None, str | None]]
DIARY_POLICIES: list[tuple[str, Policies]] = [
    (table, {"insert": ("a", None, writers), "update": ("w", writers, writers)})
    for table, writers in (
        ("public.diary_settings", ADMIN_MEMBERSHIP),
        ("public.diary_staff", ADMIN_MEMBERSHIP),
        ("public.diary_appointments", DESK_MEMBERSHIP),
    )
]
DIARY_POLICIES += [
    (
        table,
        {
            "insert": ("a", None, ADMIN_MEMBERSHIP),
            "delete": ("d", ADMIN_MEMBERSHIP, None),
        },
    )
    for table in (
        "public.diary_staff_services",
        "public.diary_staff_hours",
        "public.diary_time_off",
    )
]
# T351: the draft is an owner's or an administrator's alone, to read and to write.
DIARY_POLICIES += [
    (
        "public.diary_drafts",
        {
            "select": ("r", ADMIN_MEMBERSHIP, None),
            "insert": ("a", None, ADMIN_MEMBERSHIP),
            "update": ("w", ADMIN_MEMBERSHIP, ADMIN_MEMBERSHIP),
        },
    )
]
# T354: what was copied to Google is the switch's, so an owner's or an administrator's
# alone; "stay" deletes a copy it took back.
DIARY_POLICIES += [
    (
        "public.diary_copies",
        {
            "select": ("r", ADMIN_MEMBERSHIP, None),
            "insert": ("a", None, ADMIN_MEMBERSHIP),
            "update": ("w", ADMIN_MEMBERSHIP, ADMIN_MEMBERSHIP),
            "delete": ("d", ADMIN_MEMBERSHIP, None),
        },
    )
]
# T394: every member reads the waiting list; the desk writes it and deletes what ended.
DIARY_POLICIES += [
    (
        "public.diary_waitlist",
        {
            "insert": ("a", None, DESK_MEMBERSHIP),
            "update": ("w", DESK_MEMBERSHIP, DESK_MEMBERSHIP),
            "delete": ("d", DESK_MEMBERSHIP, None),
        },
    )
]

# The policies that are not that shape, each as (command, qual, check) exactly. The
# command is `pg_policy.polcmd`: r select, a insert, w update, d delete, * all, so a
# policy of the same clauses re-created `for all` is a finding. Only the policies of
# `businesses`, `business_members` and `audit_events` differ: the bootstrap of a
# business and its first member, and the audit insert that also names the actor.
# `businesses_select_job` is a job policy (T047) and has its own shape rule.
PINNED_POLICIES: dict[tuple[str, str], tuple[str, str | None, str | None]] = {
    ("public.businesses", "businesses_select"): (
        "r",
        (
            "(private.is_business_member(id) OR "
            "(created_by = ( SELECT auth.uid() AS uid)))"
        ),
        None,
    ),
    ("public.businesses", "businesses_insert"): (
        "a",
        None,
        "(created_by = ( SELECT auth.uid() AS uid))",
    ),
    ("public.business_members", "business_members_select"): (
        "r",
        "(user_id = ( SELECT auth.uid() AS uid))",
        None,
    ),
    ("public.business_members", "business_members_insert"): (
        "a",
        None,
        (
            "((user_id = ( SELECT auth.uid() AS uid)) AND (role = 'owner'::text) AND "
            "(EXISTS ( SELECT 1 FROM businesses b WHERE ((b.id = "
            "business_members.business_id) AND (b.created_by = ( SELECT auth.uid() AS "
            "uid))))))"
        ),
    ),
    ("public.audit_events", "audit_events_insert"): (
        "a",
        None,
        (
            "((actor_user_id = ( SELECT auth.uid() AS uid)) AND (business_id IN ( "
            "SELECT m.business_id FROM business_members m WHERE (m.user_id = ( "
            "SELECT auth.uid() AS uid)))))"
        ),
    ),
    **{
        (table, f"{table.split('.')[1]}_{command}"): pinned
        for table, policies in (
            # T303 (ADR-033, ADR-034): a calendar connection is read by every member and
            # written by an owner or an administrator only; its sealed secret and its
            # connect attempts are an owner's or an administrator's alone, even to read
            # (PostgREST exposes `public`: a viewer must not get the ciphertext). An
            # attempt a user writes names that user.
            (
                "public.integrations",
                {
                    "insert": ("a", None, ADMIN_CONNECTED_BY),
                    "update": ("w", ADMIN_MEMBERSHIP, ADMIN_MEMBERSHIP),
                    "delete": ("d", ADMIN_MEMBERSHIP, None),
                },
            ),
            (
                "public.integration_credentials",
                {
                    "select": ("r", ADMIN_MEMBERSHIP, None),
                    "insert": ("a", None, ADMIN_MEMBERSHIP),
                    "update": ("w", ADMIN_MEMBERSHIP, ADMIN_MEMBERSHIP),
                    "delete": ("d", ADMIN_MEMBERSHIP, None),
                },
            ),
            (
                "public.integration_connect_attempts",
                {
                    "select": ("r", ADMIN_MEMBERSHIP, None),
                    "insert": ("a", None, ADMIN_SELF),
                    "update": ("w", ADMIN_MEMBERSHIP, ADMIN_SELF),
                    "delete": ("d", ADMIN_MEMBERSHIP, None),
                },
            ),
            # T306 (ADR-036): every member reads the runs (membership shape); an owner
            # or an administrator inserts one, naming themselves. Nobody updates or
            # deletes one. Results have no user write policy at all.
            (
                "public.simulation_runs",
                {"insert": ("a", None, ADMIN_STARTED_BY)},
            ),
            # T309 (ADR-042, the owner's Q1): every member reads a staff reply and a
            # resume (membership shape); an owner or an administrator inserts one,
            # naming themselves. An operator or a viewer is refused by the database.
            (
                "public.staff_replies",
                {"insert": ("a", None, ADMIN_AUTHOR)},
            ),
            (
                "public.conversation_resumes",
                {"insert": ("a", None, ADMIN_RESUMED_BY)},
            ),
            # T321 (ADR-043): every member reads a block (membership shape); an owner or
            # an administrator inserts one, naming themselves, and lifts an OPEN one as
            # themselves between the transaction's start and the clock. No DELETE
            # policy.
            (
                "public.contact_blocks",
                {
                    "insert": ("a", None, ADMIN_BLOCKED_BY),
                    "update": ("w", ADMIN_OPEN, ADMIN_UNBLOCK),
                },
            ),
            # T321 (S3): the handoff insert of a user, narrowed for WhatsApp chats.
            (
                "public.handoffs",
                {"insert": ("a", None, HANDOFF_INSERT_CHECK)},
            ),
            # T452 (ADR-038): the buyer's details are an owner's or an administrator's
            # alone, to read and to write; no DELETE. The subscription and its items
            # have only the membership-shape select (every member reads); the job
            # writes them.
            (
                "public.billing_accounts",
                {
                    "select": ("r", ADMIN_MEMBERSHIP, None),
                    "insert": ("a", None, ADMIN_MEMBERSHIP),
                    "update": ("w", ADMIN_MEMBERSHIP, ADMIN_MEMBERSHIP),
                },
            ),
            # T455 (ADR-040): money is read by an owner or an administrator only, and
            # no user writes an adjustment, a statement or a line.
            (
                "public.billing_adjustments",
                {"select": ("r", ADMIN_MEMBERSHIP, None)},
            ),
            (
                "public.billing_statements",
                {"select": ("r", ADMIN_MEMBERSHIP, None)},
            ),
            (
                "public.billing_statement_lines",
                {"select": ("r", ADMIN_MEMBERSHIP, None)},
            ),
            # T457 (ADR-041): the card on file and the charges, the same.
            (
                "public.billing_payment_methods",
                {"select": ("r", ADMIN_MEMBERSHIP, None)},
            ),
            (
                "public.billing_charges",
                {"select": ("r", ADMIN_MEMBERSHIP, None)},
            ),
            # T318 (ADR-033): a connection is read by every member (membership shape)
            # and inserted and updated by an owner or an administrator; its sealed
            # token is theirs alone, even to read.
            (
                "public.channel_connections",
                {
                    "insert": ("a", None, ADMIN_MEMBERSHIP),
                    "update": ("w", ADMIN_MEMBERSHIP, ADMIN_MEMBERSHIP),
                },
            ),
            (
                "public.channel_credentials",
                {
                    "select": ("r", ADMIN_MEMBERSHIP, None),
                    "insert": ("a", None, ADMIN_MEMBERSHIP),
                    "update": ("w", ADMIN_MEMBERSHIP, ADMIN_MEMBERSHIP),
                    "delete": ("d", ADMIN_MEMBERSHIP, None),
                },
            ),
            # T303 review S1: every member reads the claims (membership shape), but
            # only an owner or an administrator takes or settles one.
            (
                "public.booking_claims",
                {
                    "insert": ("a", None, ADMIN_MEMBERSHIP),
                    "update": ("w", ADMIN_MEMBERSHIP, ADMIN_MEMBERSHIP),
                },
            ),
        )
        for command, pinned in policies.items()
    },
    **{
        (table, f"{table.split('.')[1]}_{command}"): pinned
        for table, diary in DIARY_POLICIES
        for command, pinned in diary.items()
    },
}
# The user policies (every policy that is not `to` exactly the job role) of the tables
# that have pinned ones: exactly these names. A further policy, even one of the
# membership shape, is a finding, because permissive policies add up: an extra INSERT
# policy on `audit_events` or `business_members` would widen what the pinned one allows.
PINNED_POLICY_SETS: dict[str, frozenset[str]] = {
    "public.businesses": frozenset({"businesses_select", "businesses_insert"}),
    "public.business_members": frozenset(
        {"business_members_select", "business_members_insert"}
    ),
    "public.audit_events": frozenset({"audit_events_select", "audit_events_insert"}),
    # T303: the connection, its secret and its connect attempts: one policy for each of
    # the four commands, no more (a further permissive one would widen them).
    **{
        table: frozenset(
            f"{table.split('.')[1]}_{command}"
            for command in ("select", "insert", "update", "delete")
        )
        for table in (
            "public.integrations",
            "public.integration_credentials",
            "public.integration_connect_attempts",
            "public.channel_credentials",
        )
    },
    # T318: a member's select, an owner's or an administrator's insert and update; no
    # DELETE (a disconnect is a status).
    "public.channel_connections": frozenset(
        {
            "channel_connections_select",
            "channel_connections_insert",
            "channel_connections_update",
        }
    ),
    # T306: the runs, select and insert only; the results, select only (the job writes).
    "public.simulation_runs": frozenset(
        {"simulation_runs_select", "simulation_runs_insert"}
    ),
    "public.simulation_results": frozenset({"simulation_results_select"}),
    # The claims: select, insert and update, no DELETE.
    "public.booking_claims": frozenset(
        {"booking_claims_select", "booking_claims_insert", "booking_claims_update"}
    ),
    # T452: the account's select, insert and update (no DELETE); a member's select only
    # on the subscription and its items (nobody writes them as a user).
    "public.billing_accounts": frozenset(
        {
            "billing_accounts_select",
            "billing_accounts_insert",
            "billing_accounts_update",
        }
    ),
    "public.billing_subscriptions": frozenset({"billing_subscriptions_select"}),
    "public.billing_subscription_items": frozenset(
        {"billing_subscription_items_select"}
    ),
    # T309: a member's select and an owner's or an administrator's insert; no more.
    "public.staff_replies": frozenset({"staff_replies_select", "staff_replies_insert"}),
    "public.conversation_resumes": frozenset(
        {"conversation_resumes_select", "conversation_resumes_insert"}
    ),
    # T321: a member's select, an owner's or an administrator's insert and unblock; no
    # DELETE. And the handoffs: a member's select and the narrowed insert, no more.
    "public.contact_blocks": frozenset(
        {"contact_blocks_select", "contact_blocks_insert", "contact_blocks_update"}
    ),
    "public.handoffs": frozenset({"handoffs_select", "handoffs_insert"}),
    # T453: the usage ledger has a member's select and nothing else (no user writes it).
    "public.usage_events": frozenset({"usage_events_select"}),
    # T455: the select of an owner or an administrator and nothing else.
    "public.billing_adjustments": frozenset({"billing_adjustments_select"}),
    "public.billing_statements": frozenset({"billing_statements_select"}),
    "public.billing_statement_lines": frozenset({"billing_statement_lines_select"}),
    # T347: exactly the select and the two writes each table has.
    **{
        f"public.{table}": frozenset(
            f"{table}_{command}" for command in ("select", "insert", change)
        )
        for table, change in (
            ("diary_settings", "update"),
            ("diary_staff", "update"),
            ("diary_appointments", "update"),
            ("diary_staff_services", "delete"),
            ("diary_staff_hours", "delete"),
            ("diary_time_off", "delete"),
            ("diary_drafts", "update"),
        )
    },
    **{
        f"public.{table}": frozenset(
            f"{table}_{command}" for command in ("select", "insert", "update", "delete")
        )
        for table in ("diary_copies", "diary_waitlist")
    },
    # T457: the same.
    "public.billing_payment_methods": frozenset({"billing_payment_methods_select"}),
    "public.billing_charges": frozenset({"billing_charges_select"}),
}
# `pg_policy.polcmd` letters that change a row: UPDATE, DELETE, ALL.
CHANGING_POLICY_COMMANDS = ("w", "d", "*")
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
MANAGED_ALLOWED_THROWAWAY = frozenset(
    {
        "auth.users",
        "auth.uid()",
        "auth.jwt()",
        # T206: the stand-in `storage` tables the fixture makes for the bucket and the
        # policies on `storage.objects` (`stub_storage_sql`).
        "storage.buckets",
        "storage.objects",
    }
)
# The one publication Supabase creates. It must publish none of our tables (S5).
PUBLICATIONS_ALLOWED = frozenset({"supabase_realtime"})
# Role memberships among the API-reachable roles (S9): (role, member). Read on the
# shared database; anything else, such as `grant authenticated to anon`, is a finding.
# T043 (ADR-044 decision 1): the worker logs in as `aibos_worker`, the member of the two
# roles it switches to; the API login is a member of `authenticated` only. Before the
# window (`job["worker"]` false: `real` until then) the older two rows stand instead.
MEMBERSHIPS_ALLOWED = frozenset(
    {
        ("aibos_job", "aibos_worker"),
        ("aibos_queue", "aibos_worker"),
        ("anon", "authenticator"),
        ("authenticated", "aibos_api"),
        ("authenticated", "authenticator"),
        ("service_role", "authenticator"),
    }
)
MEMBERSHIPS_BEFORE_T043 = frozenset(
    {
        ("aibos_job", "aibos_api"),
        ("aibos_queue", "aibos_api"),
        ("anon", "authenticator"),
        ("authenticated", "aibos_api"),
        ("authenticated", "authenticator"),
        ("service_role", "authenticator"),
    }
)
# What must be there where T043 is applied: a worker that cannot become the job role or
# the queue role is a broken install, not a safe one.
MEMBERSHIPS_REQUIRED_T043 = frozenset(
    {("aibos_job", "aibos_worker"), ("aibos_queue", "aibos_worker")}
)
# Schema ACLs (S4): the grantees allowed besides the owner, USAGE only, for `public`.
PUBLIC_SCHEMA_GRANTEES = frozenset(
    {"PUBLIC", "postgres", "anon", "authenticated", "service_role"}
)
API_REACHABLE = (
    "aibos_api",
    "aibos_worker",
    "aibos_job",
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
DEFINERS_BASE = {
    "private.is_business_member(uuid)": "authenticated",
    "procrastinate.aibos_enqueue_v1(text, jsonb)": "aibos_api",
}
# T315 (ADR-032 decision 1): the webhook's lookup, executable by `aibos_api` only until
# T043 moved it to `aibos_worker` (ADR-044 decision 5; the API login is no longer the
# worker's). Expected where `job["channels"]` (the migration is applied); allowed
# nowhere else.
LOOKUP_SIG = "private.channel_connection_for_webhook(text, text)"
# T315 fix pass (ADR-032 decision 6): the delayed, deduplicated enqueue, executable by
# the JOB role only (its name differs per target: the value here is the marker `job`).
ENQUEUE_ONCE_SIG = "procrastinate.aibos_enqueue_v2(text, jsonb, text, double precision)"
# T379 (ADR-047): the same two with a lane, a priority and a place: the plain one for
# the API's login and the job role, the delayed, deduplicated one for the job role only.
# Expected where `job["lanes"]` (the migrations are applied); allowed nowhere else.
LANE_ENQUEUE_SIG = "procrastinate.aibos_enqueue_v3(text, jsonb, text, integer, integer)"
LANE_ENQUEUE_ONCE_SIG = (
    "procrastinate.aibos_enqueue_v4(text, jsonb, text, integer, integer, text, "
    "double precision)"
)
DEFINERS = {**DEFINERS_BASE, LOOKUP_SIG: "aibos_api", ENQUEUE_ONCE_SIG: "job"}
# T383 (ADR-050): the limits every copy of the server shares. Three definers, executable
# by `authenticated` alone, and the one relation `private` may hold, which nobody but
# its owner may touch. Expected where `job["limits"]`; allowed nowhere else.
LIMIT_SIGS = (
    "private.take_allowance(text, integer, double precision)",
    "private.take_place(text, uuid, integer, double precision)",
    "private.leave_place(uuid)",
)
LIMITS_TABLE = "private.limit_uses"
# Why it may stand without a `business_id`: it holds an id, a kind and a time only.
LIMITS_COLUMNS = ["id", "kind", "subject_id", "expires_at"]
# T043 (ADR-044 decision 7): the sealed WhatsApp token of one connection of the business
# in the job's own scope, executable by the job role only (the marker `job`). Expected
# where `job["worker"]` (T043's grants file is applied); allowed nowhere else.
TOKEN_SIG = "private.job_channel_token(uuid, uuid, text)"
# T323 (ADR-039): the platform's model spend as one number, executable by `aibos_api`
# only.
# Expected where `job["spend"]` (the migration is applied); allowed nowhere else.
PLATFORM_SPEND_SIG = "private.platform_llm_spend(integer, numeric)"
# T455 (ADR-040): the period close's lookup, executable by `aibos_api` (the worker's
# login) only. Expected where `job["statements"]` (the migration is applied); allowed
# nowhere else.
DUE_SIG = "private.billing_due_businesses(integer)"
# T457 (ADR-041): the collection's lookup, the same shape. Expected where
# `job["payments"]`.
COLLECT_SIG = "private.billing_collect_due(integer)"
# T331 (ADR-030 note, ADR-034 decision 12): the claims sweep's lookup of the businesses
# with claims to reconcile or sweep, executable by the worker's login only. Expected
# where `job["claims_sweep"]` (the migration is applied); allowed nowhere else.
CLAIMS_DUE_SIG = "private.calendar_claims_due(integer, integer, integer)"
# T381 (ADR-051): the watch. Across businesses, so definer functions: the worker's login
# alone, except the health one (the API's login alone) and the definition of a waiting
# message, which no role but the owner calls. Expected where `job["watch"]`.
WATCH_SIGS: dict[str, str | tuple[str, ...]] = {
    "private.watch_unanswered(integer)": (),
    "private.watch_waiting(integer)": "aibos_worker",
    "private.watch_beat(text[])": "aibos_worker",
    "private.watch_look_age()": "aibos_worker",
    "private.watch_numbers(integer, integer, integer)": "aibos_worker",
    "private.watch_pickup(integer, integer, integer)": "aibos_worker",
    "private.watch_incidents()": "aibos_worker",
    "private.watch_open(text, uuid, uuid, integer, integer)": "aibos_worker",
    "private.watch_close(text, uuid)": "aibos_worker",
    "private.watch_remind(integer)": "aibos_worker",
    "private.watch_claim_mail(integer)": "aibos_worker",
    "private.watch_mail_done(uuid[], text, boolean)": "aibos_worker",
    "private.service_health(integer, integer)": "aibos_api",
}
# Its three tables, in `private` so no role reaches them: not tenant tables (no policy,
# no grant at all), whatever ids they hold (`watch_table_findings`).
WATCH_TABLES = frozenset(
    {"private.watch_beats", "private.watch_incidents", "private.watch_pickups"}
)
# T384 (ADR-053): the clean-up of old data. One salon's functions are the job role's
# alone, the two across salons the worker's login's; what both build on, and erasing one
# customer, are the owner's. Expected where `job["retention"]`.
RETENTION_SIGS: dict[str, str | tuple[str, ...]] = {
    "private.retention_start(jsonb)": "job",
    "private.retention_delete(text, jsonb, integer)": "job",
    "private.retention_files(jsonb, integer)": "job",
    "private.retention_file_deleted(uuid, jsonb)": "job",
    "private.retention_finish()": "job",
    "private.retention_due(integer)": "aibos_worker",
    "private.retention_jobs(jsonb, integer)": "aibos_worker",
    "private.retention_since(jsonb, text)": (),
    "private.retention_chats(uuid, jsonb, text, uuid[], integer)": (),
    "private.retention_taken(uuid, uuid[])": (),
    "private.retention_messages(uuid, jsonb, integer)": (),
    "private.retention_base(uuid)": (),
    "private.retention_simulations(uuid, jsonb, integer)": (),
    "private.retention_snapshots(uuid, jsonb, text)": (),
    "private.retention_diary_links(uuid)": (),
    "private.retention_appointments(uuid, jsonb, integer)": (),
    "private.retention_contacts(uuid, jsonb, uuid[], integer)": (),
    "private.retention_suggestions(uuid, jsonb, integer)": (),
    "private.retention_sources(uuid, jsonb, integer)": (),
    "private.retention_finished_jobs(jsonb, integer)": (),
    "private.retention_counts(uuid, jsonb)": (),
    "private.retention_salon(boolean)": (),
    "private.retention_drop_chats(uuid, uuid[], timestamp with time zone)": (),
    "private.retention_hold_identities(uuid, uuid)": (),
    "private.retention_drop_contacts(uuid, uuid[])": (),
    "private.retention_add(uuid, text, integer)": (),
    "private.erase_customer(uuid, uuid, text, boolean)": (),
}
# T394 (ADR-046, the owner's yes of 2027-01-02): how a waiting request ends from the
# worker. Expected where `job["waitlist"]`.
WAITLIST_SIGS: dict[str, str | tuple[str, ...]] = {
    "private.waitlist_asks(uuid)": "job",
    "private.waitlist_end(uuid, uuid[])": "job",
    "private.waitlist_clean()": "job",
}
# The switch and the last look at each salon: the owner's alone, as the watch's tables.
RETENTION_TABLES = frozenset({"private.retention_switch", "private.retention_runs"})
# T384 review S2: of a source a user updates what reading it again writes, never when
# it was sent or that its file is gone. Expected where `job["retention"]`.
RETENTION_COLUMN_GRANTS: dict[str, ColumnGrant] = {
    "public.knowledge_sources": ColumnGrant(
        None,
        (),
        (
            "dropped_count",
            "failure_code",
            "finished_at",
            "known_count",
            "over_cap_count",
            "rejected_before_count",
            "started_at",
            "status",
            "suggested_count",
            "suggested_kinds",
            "updated_at",
        ),
    ),
}
TOLERATED_SCHEMA = re.compile(r"^aibos_jobs_test_[0-9a-f]{32}$")
SETTING_ROLES = ("aibos_api", "aibos_worker", "aibos_queue", "aibos_job")
JOB_ROLE = "aibos_job"
HELPER_SIG = "private.job_business_id()"
# T4 for the job role: the privileges it may hold on each tenant table, and (where
# T047 is applied) must hold. A literal, so a table that gives the job role anything
# is a reviewed edit of this file, and the job matrix forces a case for it (Q3,
# 2026-12-01: a job reads its own `businesses` row and nothing else).
# T206 (owner, 2026-12-06, question 1): the job also reads the sources, their pages, the
# Brain and the suggestions, and writes exactly the columns below. `JOB_GRANTS_T047` is
# what a database holds before that migration: the required check applies it alone to
# a database without `knowledge_sources`.
BRAIN_TABLES = (
    "public.business_locations",
    "public.business_hours",
    "public.services",
    "public.employees",
    "public.policies",
    "public.faqs",
    "public.preferences",
)
JOB_GRANTS_T047: dict[str, tuple[str, ...]] = {"public.businesses": ("SELECT",)}
JOB_GRANTS_T206: dict[str, tuple[str, ...]] = {
    **JOB_GRANTS_T047,
    "public.knowledge_sources": ("SELECT",),
    "public.documents": ("SELECT",),
    "public.proposals": ("SELECT",),
    **{table: ("SELECT",) for table in BRAIN_TABLES},
}
# T315 (owner, 2026-12-11, question 1 and two follow-ups; ADR-032 decision 3): the
# webhook and the worker write a chat: INSERT on ten tables, SELECT on those and on four
# more, and
# the column-level UPDATEs of `JOB_COLUMN_GRANTS` (a table that holds only those has no
# table-level UPDATE here). Required only where `job["channels"]`, allowed everywhere.
T315_WRITTEN = (
    "public.channel_messages",
    "public.contacts",
    "public.contact_identities",
    "public.conversations",
    "public.conversation_events",
    "public.tool_invocations",
    "public.messages_taken",
    "public.handoffs",
    "public.bookings",
    "public.leads",
)
JOB_GRANTS_T315: dict[str, tuple[str, ...]] = {
    **{table: ("SELECT", "INSERT") for table in T315_WRITTEN},
    "public.snapshots": ("SELECT",),
    "public.active_snapshots": ("SELECT",),
    "public.channel_connections": ("SELECT",),
    "public.llm_calls": ("SELECT",),
}
# T303 (owner, 2026-12-11, question 4; ADR-034 decision 9): the worker books in Google.
# It reads the connection and its sealed token, and (in `JOB_COLUMN_GRANTS`) marks the
# connection, takes a booking claim and settles it. Nothing on the connect
# attempts; T331 later adds DELETE on the claims alone (below). Required only where
# `job["integrations"]`.
JOB_GRANTS_T303: dict[str, tuple[str, ...]] = {
    "public.integrations": ("SELECT",),
    "public.integration_credentials": ("SELECT",),
    "public.booking_claims": ("SELECT",),
}
# T306 (owner, 2026-12-14, question 4; ADR-036): the worker plays a run's scenarios. It
# reads the run and writes one result per scenario; no UPDATE, no DELETE. Required only
# where `job["simulation"]`.
JOB_GRANTS_T306: dict[str, tuple[str, ...]] = {
    "public.simulation_runs": ("SELECT",),
    "public.simulation_results": ("SELECT", "INSERT"),
}
# T452 (the brief of 2026-12-16; ADR-038): the billing service starts a trial and
# moves the status as the job principal. It reads and inserts the subscription and its
# items (INSERT only through the named columns of `JOB_COLUMN_GRANTS`), moves the status
# and closes an item; nothing on the account, no DELETE. Required only where
# `job["billing"]`.
JOB_GRANTS_T452: dict[str, tuple[str, ...]] = {
    "public.billing_subscriptions": ("SELECT",),
    "public.billing_subscription_items": ("SELECT",),
}
# T455 (the owner's go of 2026-12-16; ADR-040): the period close reads the usage ledger
# and the adjustments and writes the adjustments, the statements and their lines (INSERT
# of named columns, never UPDATE or DELETE); `next_close_at` is a column grant of
# `JOB_COLUMN_GRANTS`. Required only where `job["statements"]`.
JOB_GRANTS_T455: dict[str, tuple[str, ...]] = {
    "public.usage_events": ("SELECT",),
    "public.billing_adjustments": ("SELECT",),
    "public.billing_statements": ("SELECT",),
    "public.billing_statement_lines": ("SELECT",),
}
# T457 (the owner's go of 2026-12-16; ADR-041): the collection reads the buyer's
# details, the
# card and the charges and writes the card and the charges (named columns, in
# `JOB_COLUMN_GRANTS`); `next_collect_at` is a column grant too. Required only where
# `job["payments"]`.
JOB_GRANTS_T457: dict[str, tuple[str, ...]] = {
    "public.billing_accounts": ("SELECT",),
    "public.billing_payment_methods": ("SELECT",),
    "public.billing_charges": ("SELECT",),
}
# T309 (ADR-042): the worker sends a person's reply and the turn reads whether a chat
# was resumed; it writes neither table (its INSERT on `channel_messages` covers the
# reply's row). Required only where `job["inbox"]`.
JOB_GRANTS_T309: dict[str, tuple[str, ...]] = {
    "public.staff_replies": ("SELECT",),
    "public.conversation_resumes": ("SELECT",),
}
# T318 (the owner's Q1, 2026-12-17; ADR-033): the worker opens the WhatsApp token
# to send. SELECT only. Required only where `job["channel_token"]`.
JOB_GRANTS_T318: dict[str, tuple[str, ...]] = {
    "public.channel_credentials": ("SELECT",),
}
# T321 (ADR-043): the webhook and the worker read whether a contact is blocked, and
# since when; a block is the owner's act, so they write nothing. Required only where
# `job["blocks"]`.
JOB_GRANTS_T321: dict[str, tuple[str, ...]] = {
    "public.contact_blocks": ("SELECT",),
}
# T331: the sweep deletes the claims that are settled with a booking, old, or its own
# leftover (and the reconciler's own after a refused look), as the job, in the
# business's scope, by the policy `booking_claims_delete_job`. Required only where
# `job["claims_sweep"]`.
JOB_GRANTS_T331: dict[str, tuple[str, ...]] = {
    "public.booking_claims": ("DELETE",),
}
# T352 (the owner's "yes" of 2026-12-30; ADR-046): the worker reads our diary and adds
# appointments, through the named columns of `JOB_COLUMN_GRANTS`; no UPDATE, no DELETE.
# Required only where `job["diary"]`.
JOB_GRANTS_T352: dict[str, tuple[str, ...]] = {
    "public.diary_settings": ("SELECT",),
    "public.diary_staff": ("SELECT",),
    "public.diary_staff_services": ("SELECT",),
    "public.diary_staff_hours": ("SELECT",),
    "public.diary_time_off": ("SELECT",),
    "public.diary_appointments": ("SELECT",),
}
_JOB_GRANT_SETS = (
    JOB_GRANTS_T206,
    JOB_GRANTS_T315,
    JOB_GRANTS_T303,
    JOB_GRANTS_T306,
    JOB_GRANTS_T452,
    JOB_GRANTS_T455,
    JOB_GRANTS_T457,
    JOB_GRANTS_T309,
    JOB_GRANTS_T318,
    JOB_GRANTS_T321,
    JOB_GRANTS_T331,
    JOB_GRANTS_T352,
)
JOB_GRANTS: dict[str, tuple[str, ...]] = {
    table: tuple(
        sorted(set().union(*(grants.get(table, ()) for grants in _JOB_GRANT_SETS)))
    )
    for table in sorted(set().union(*_JOB_GRANT_SETS))
}
# Column-level privileges of the job role: table -> privilege -> its columns, as a
# literal, so a column given to the job is a reviewed edit of this file. A job INSERT
# into `proposals` names no `status`, `change_id`, `before`, `after`, `created_by`,
# `decided_by` or `decided_at` (so a row is `proposed`, with no person, and the
# owner's path is shut by the table's own checks); its UPDATE sets `status` and
# `decided_at` only (the `superseded` decision).
JOB_COLUMN_GRANTS: dict[str, dict[str, tuple[str, ...]]] = {
    "public.knowledge_sources": {
        "UPDATE": (
            "characters",
            "dropped_count",
            "failure_code",
            "file_type",
            "finished_at",
            "known_count",
            "over_cap_count",
            "pages",
            "pages_not_read",
            "pages_without_text",
            "rejected_before_count",
            "sha256",
            "size_bytes",
            "started_at",
            "status",
            "suggested_count",
            "suggested_kinds",
            "updated_at",
        )
    },
    # T207 (owner, 2026-12-07, question 2): a website's pages. No `id` and no
    # `created_at`: the server makes them. T378 adds `page_number`, a file's page.
    "public.documents": {
        "INSERT": (
            "business_id",
            "page_number",
            "page_url",
            "position",
            "source_id",
            "text",
        )
    },
    "public.proposals": {
        "INSERT": (
            "business_id",
            "confidence",
            "entry_id",
            "id",
            "kind",
            "match_key",
            "note",
            "quote",
            "source",
            "source_date",
            "source_date_kind",
            "source_name",
            "source_place",
            "suggested",
        ),
        "UPDATE": ("decided_at", "status"),
    },
    "public.llm_calls": {"INSERT": LLM_CALL_INSERT_COLUMNS},
    "public.audit_events": {"INSERT": AUDIT_INSERT_COLUMNS},
    # T381 (the owner's yes of 2027-01-01): what a refused send found out about the
    # connection. Never its status, account id or business.
    "public.channel_connections": {
        "UPDATE": ("last_check_code", "last_checked_at", "updated_at")
    },
    # T315 (owner, 2026-12-11): the provider's id and the delivery status of a message
    # she sent, and the phone of a contact learnt later. Nothing else of either row
    # changes.
    "public.channel_messages": {
        "UPDATE": (
            "delivery_error_code",
            "delivery_status",
            "delivery_status_at",
            "provider_message_id",
        )
    },
    "public.contacts": {"UPDATE": ("phone", "phone_verified")},
    # T303 (owner, 2026-12-11, question 4): a job marks a connection `needs_reconnect`
    # (review S3: not its last check, which is the owner's), takes a claim naming four
    # columns (the lease is the default's) and settles it. Nothing else of either row.
    "public.integrations": {"UPDATE": ("status", "updated_at")},
    "public.booking_claims": {
        "INSERT": ("booking_key", "business_id", "ends_at", "starts_at"),
        "UPDATE": ("lease_ends_at", "outcome", "settled_at"),
    },
    # T452: the status moves (and the cancel time is stamped); an item is closed. The
    # cycle, the anchor, the catalog version and a trial's end never move.
    # Its INSERT names the columns too: a job cannot set an id or a timestamp.
    "public.billing_subscriptions": {
        "INSERT": (
            "anchor_date",
            "business_id",
            "catalog_version",
            "cycle",
            "status",
            "trial_ends_at",
        ),
        "UPDATE": (
            "canceled_at",
            "next_close_at",
            "next_collect_at",
            "status",
            "updated_at",
        ),
    },
    "public.billing_subscription_items": {
        "INSERT": (
            "active_from",
            "business_id",
            "price_id",
            "quantity",
            "subscription_id",
        ),
        "UPDATE": ("active_to", "updated_at"),
    },
    # T453: the usage ledger. The job inserts five named columns (`recorded_at` is the
    # database's clock); no SELECT (the writer counts rows, never reads one), no UPDATE,
    # no DELETE. The same go as T452's (2026-12-16, ADR-038 note).
    "public.usage_events": {
        "INSERT": ("business_id", "metric", "quantity", "source_kind", "source_id"),
    },
    # T455: the close writes an adjustment (the operator's script, and the credit a
    # statement carried forward), a statement and its lines. Named columns: the id and
    # the timestamps are the server's. No UPDATE on any of them.
    "public.billing_adjustments": {
        "INSERT": (
            "amount_minor",
            "basis_points",
            "business_id",
            "currency",
            "kind",
            "reason",
            "source",
        ),
    },
    "public.billing_statements": {
        "INSERT": (
            "adjustment_ids",
            "business_id",
            "carry_forward_minor",
            "catalog_version",
            "currency",
            "fingerprint",
            "gross_minor",
            "limits_exceeded",
            "net_minor",
            "period_days",
            "period_end",
            "period_end_day",
            "period_first_day",
            "period_number",
            "period_start",
            "subscription_id",
            "trial_end_day",
            "trial_usage",
            "usage",
            "vat_basis_points",
            "vat_minor",
        ),
    },
    "public.billing_statement_lines": {
        "INSERT": (
            "amount_minor",
            "business_id",
            "currency",
            "kind",
            "metric",
            "position",
            "price_id",
            "quantity",
            "reason",
            "statement_id",
        ),
    },
    # T457: the card (sealed token; a replaced card is marked, never revived) and the
    # charges (a row is written `pending` or `failed`; a pending or unknown one is
    # settled).
    "public.billing_payment_methods": {
        "INSERT": (
            "business_id",
            "ciphertext",
            "expiry_month",
            "expiry_year",
            "id",
            "key_id",
            "last_four",
            "nonce",
            "provider",
        ),
        "UPDATE": ("replaced_at", "status"),
    },
    "public.billing_charges": {
        "INSERT": (
            "amount_minor",
            "attempt",
            "business_id",
            "currency",
            "idempotency_key",
            "payment_method_id",
            "reason",
            "retry_at",
            "statement_id",
            "status",
        ),
        "UPDATE": (
            "allocation_number",
            "document_number",
            "lookups",
            "next_lookup_at",
            "provider_reference",
            "reason",
            "retry_at",
            "settled_at",
            "status",
        ),
    },
    # T352: an appointment a customer booked. The server makes the id, the status
    # (`booked`) and the two timestamps.
    "public.diary_appointments": {
        "INSERT": (
            "answers",
            "business_id",
            "customer_name",
            "ends_at",
            "phone",
            "request_key",
            "service_id",
            "service_name",
            "staff_id",
            "starts_at",
        ),
        # T353 (the owner's "yes" of 2026-12-31): the customer's move or cancel, only
        # by the narrowed policy of `JOB_NARROWED`.
        "UPDATE": (
            "customer_change",
            "ends_at",
            "staff_id",
            "starts_at",
            "status",
            "updated_at",
        ),
    },
}
# Required only where `job["channels"]` (T315's migration is applied), allowed on
# every one.
T315_COLUMN_KEYS = frozenset(
    {("public.channel_messages", "UPDATE"), ("public.contacts", "UPDATE")}
)
# The same for T381's (required only where `job["watch"]`).
T381_COLUMN_KEYS = frozenset({("public.channel_connections", "UPDATE")})
# The same for T303's (required only where `job["integrations"]`).
T303_COLUMN_KEYS = frozenset(
    {
        ("public.integrations", "UPDATE"),
        ("public.booking_claims", "INSERT"),
        ("public.booking_claims", "UPDATE"),
    }
)
# The same for T452's (required only where `job["billing"]`).
T452_COLUMN_KEYS = frozenset(
    {
        ("public.billing_subscriptions", "INSERT"),
        ("public.billing_subscriptions", "UPDATE"),
        ("public.billing_subscription_items", "INSERT"),
        ("public.billing_subscription_items", "UPDATE"),
        # T453's ledger arrives in the same window.
        ("public.usage_events", "INSERT"),
    }
)
# The same for T455's (required only where `job["statements"]`).
T455_COLUMN_KEYS = frozenset(
    {
        ("public.billing_adjustments", "INSERT"),
        ("public.billing_statements", "INSERT"),
        ("public.billing_statement_lines", "INSERT"),
    }
)
# The same for T457's (required only where `job["payments"]`).
T457_COLUMN_KEYS = frozenset(
    {
        ("public.billing_payment_methods", "INSERT"),
        ("public.billing_payment_methods", "UPDATE"),
        ("public.billing_charges", "INSERT"),
        ("public.billing_charges", "UPDATE"),
    }
)
# The same for T352's (required only where `job["diary"]`).
T352_COLUMN_KEYS = frozenset({("public.diary_appointments", "INSERT")})
# The same for T353's (required only where `job["diary_changes"]`).
T353_COLUMN_KEYS = frozenset({("public.diary_appointments", "UPDATE")})
# What T455's migration added to a list above: required only where `job["statements"]`,
# allowed on every database.
T455_JOB_COLUMNS: dict[tuple[str, str], tuple[str, ...]] = {
    ("public.billing_subscriptions", "UPDATE"): ("next_close_at",),
}
# What T457's migration added to a list above: required only where `job["payments"]`.
T457_JOB_COLUMNS: dict[tuple[str, str], tuple[str, ...]] = {
    ("public.billing_subscriptions", "UPDATE"): ("next_collect_at",),
}
# What T207's migration added to the list above: required only on a database that has
# `knowledge_sources.address` (`job["websites"]`), allowed on every one.
T207_JOB_COLUMNS: dict[tuple[str, str], tuple[str, ...]] = {
    ("public.knowledge_sources", "UPDATE"): (
        "characters",
        "pages",
        "pages_not_read",
        "pages_without_text",
        "suggested_kinds",
    ),
    ("public.documents", "INSERT"): (
        "business_id",
        "page_url",
        "position",
        "source_id",
        "text",
    ),
}
# T378 (owner, 2027-01-01): the worker writes what it measured of a file, and now writes
# a file's pages too. Required only where `job["uploads"]`, allowed on every database.
T378_JOB_COLUMNS: dict[tuple[str, str], tuple[str, ...]] = {
    ("public.knowledge_sources", "UPDATE"): ("file_type", "sha256", "size_bytes"),
    ("public.documents", "INSERT"): ("page_number",),
}
# The one shape of a job policy's expression, as `pg_get_expr` prints it (`id` on the
# root, `business_id` elsewhere).
JOB_POLICY_EXPRESSION = (
    "({key} = ( SELECT private.job_business_id() AS job_business_id))"
)
# T206 (owner, 2026-12-06; review R2, S3; ADR-020 note, ADR-026): the one table whose
# job policies are NARROWER than the one shape. A job's suggestion is from a file or a
# website (never of T301's configuration, which is the owner's alone), `proposed`, with
# no person and no before or after; it may close only such an
# open one, and only as `superseded` with no person. Pinned literally, as `pg_get_expr`
# prints them ((table, policy) -> (command, qual, check)); every other job policy keeps
# the one shape.
_JOB = "(business_id = ( SELECT private.job_business_id() AS job_business_id))"
_FROM = "(source = ANY (ARRAY['file'::text, 'website'::text]))"
# T043 (Phase 2 security pass, item 3): a list, not a refusal. Before T043 the job
# insert refused only `configuration`; now it accepts the five kinds a source can name
# (`sources/verify.py` KINDS) and nothing else, so a later kind is closed to jobs.
_KIND_LIMIT = (
    "(kind = ANY (ARRAY['service'::text, 'hours'::text, 'policy'::text, "
    "'employee'::text, 'faq'::text])) "
)
_KIND_BEFORE_T043 = "(kind <> 'configuration'::text) "
JOB_NARROWED: dict[tuple[str, str], tuple[str, str | None, str | None]] = {
    ("public.proposals", "proposals_insert_job"): (
        "a",
        None,
        (
            f"({_JOB} AND {_FROM} AND "
            # T043 (Phase 2 security pass, item 3): the five kinds a source can name
            f"{_KIND_LIMIT}AND "
            "(status = 'proposed'::text) AND "
            "(created_by IS NULL) AND (decided_by IS NULL) AND (before IS NULL) AND "
            "(after IS NULL))"
        ),
    ),
    ("public.proposals", "proposals_update_job"): (
        "w",
        f"({_JOB} AND (status = 'proposed'::text) AND {_FROM})",
        (
            f"({_JOB} AND (status = 'superseded'::text) AND {_FROM} AND "
            "(decided_by IS NULL))"
        ),
    ),
    # T452 (security review): a job starts a subscription only as `trialing` and
    # touches only one that is not `canceled` (final in the database as well as in code;
    # a trigger is not allowed on a tenant table, T6).
    ("public.billing_subscriptions", "billing_subscriptions_insert_job"): (
        "a",
        None,
        f"({_JOB} AND (status = 'trialing'::text))",
    ),
    ("public.billing_subscriptions", "billing_subscriptions_update_job"): (
        "w",
        f"({_JOB} AND (status <> 'canceled'::text))",
        _JOB,
    ),
    # T457 (ADR-041): a card is added `active` and only an active one is replaced (never
    # revived); a charge is written `pending` or `failed` and only a `pending` or
    # `unknown`
    # one is settled: a settled charge is final in the database.
    ("public.billing_payment_methods", "billing_payment_methods_insert_job"): (
        "a",
        None,
        f"({_JOB} AND (status = 'active'::text))",
    ),
    ("public.billing_payment_methods", "billing_payment_methods_update_job"): (
        "w",
        f"({_JOB} AND (status = 'active'::text))",
        f"({_JOB} AND (status = 'replaced'::text))",
    ),
    ("public.billing_charges", "billing_charges_insert_job"): (
        "a",
        None,
        f"({_JOB} AND (status = ANY (ARRAY['pending'::text, 'failed'::text])))",
    ),
    ("public.billing_charges", "billing_charges_update_job"): (
        "w",
        f"({_JOB} AND (status = ANY (ARRAY['pending'::text, 'unknown'::text])))",
        _JOB,
    ),
    # T353: the worker changes only an appointment the receptionist booked that is
    # still booked and ahead by the database's clock, and only to a marked move or a
    # marked cancellation.
    ("public.diary_appointments", "diary_appointments_update_job"): (
        "w",
        (
            f"({_JOB} AND by_receptionist AND (status = 'booked'::text) AND "
            "(starts_at > now()))"
        ),
        (
            f"({_JOB} AND by_receptionist AND (starts_at > now()) AND "
            "(((status = 'booked'::text) AND (customer_change = 'moved'::text)) OR "
            "((status = 'cancelled'::text) AND "
            "(customer_change = 'cancelled'::text))))"
        ),
    ),
}
# What the same policy is on a database before T043's migrations (`real` until the
# window): without the kind limit. Read only where `job["worker"]` is false.
JOB_NARROWED_BEFORE_T043: dict[tuple[str, str], tuple[str, str | None, str | None]] = {
    ("public.proposals", "proposals_insert_job"): (
        "a",
        None,
        JOB_NARROWED[("public.proposals", "proposals_insert_job")][2].replace(  # type: ignore[union-attr]
            _KIND_LIMIT, _KIND_BEFORE_T043
        ),
    ),
}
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


def api_reachable(names: RoleNames) -> tuple[str, ...]:
    """The API-reachable roles, each under its name on this database (T043: the four
    roles of the design are stand-ins in mode B)."""
    mapping = {
        JOB_ROLE: names.job,
        "aibos_api": names.api,
        "aibos_worker": names.worker,
        "aibos_queue": names.queue,
    }
    return tuple(mapping.get(r, r) for r in API_REACHABLE)


def array_of(names: tuple[str, ...]) -> str:
    return "array[" + ", ".join(sql_literal(r) for r in names) + "]"


QUEUE_FORBIDDEN_ARRAY = (
    "array[" + ", ".join(sql_literal(r) for r in QUEUE_FORBIDDEN_ROLES) + "]"
)
RELKIND_ACL = "(case c.relkind when 'S' then 's' else 'r' end)::\"char\""
BUSINESS_ID_ATTNUM = (
    "(select attnum from pg_attribute where attrelid = c.oid "
    "and attname = 'business_id' and not attisdropped)"
)


def facts_sql(job_role: str, names: RoleNames | None = None) -> str:
    """The catalog query, with the four roles under their names on this database (the
    real ones, or the run's stand-ins in the fixture's mode B). `job_role` alone names
    the job role and leaves the other three real (a database before T043)."""
    names = (names or RoleNames())._replace(job=job_role)
    reachable = api_reachable(names)
    return (
        _FACTS_TEMPLATE.replace("{API_ROLES_ARRAY}", array_of(reachable))
        .replace("{OWNED_BY_US}", array_of(("postgres", *reachable)))
        .replace("{JOB_ROLE_LITERAL}", sql_literal(job_role))
        .replace("{API_LITERAL}", sql_literal(names.api))
        .replace("{WORKER_LITERAL}", sql_literal(names.worker))
        .replace("{QUEUE_LITERAL}", sql_literal(names.queue))
    )


_FACTS_TEMPLATE = f"""
select jsonb_build_object(
  'job', jsonb_build_object(
    'role', {{JOB_ROLE_LITERAL}},
    'names', jsonb_build_object(
      'api', {{API_LITERAL}}, 'worker', {{WORKER_LITERAL}},
      'job', {{JOB_ROLE_LITERAL}}, 'queue', {{QUEUE_LITERAL}}),
    'exists', exists (select from pg_roles where rolname = {{JOB_ROLE_LITERAL}}),
    'applied', to_regprocedure('private.job_business_id()') is not null,
    'worker', to_regprocedure('private.job_channel_token(uuid, uuid, text)')
      is not null,
    'sources', to_regclass('public.knowledge_sources') is not null,
    'channels', to_regclass('public.channel_connections') is not null,
    'watch', to_regclass('private.watch_incidents') is not null,
    'retention', to_regclass('private.retention_switch') is not null,
    'waitlist', to_regclass('public.diary_waitlist') is not null,
    'spend', to_regprocedure(
      'private.platform_llm_spend(integer, numeric)') is not null,
    'integrations', to_regclass('public.integrations') is not null,
    'simulation', to_regclass('public.simulation_runs') is not null,
    'billing', to_regclass('public.billing_subscriptions') is not null,
    'statements', to_regclass('public.billing_statements') is not null,
    'payments', to_regclass('public.billing_charges') is not null,
    'inbox', to_regclass('public.staff_replies') is not null,
    'channel_token', to_regclass('public.channel_credentials') is not null,
    'blocks', to_regclass('public.contact_blocks') is not null,
    'claims_sweep', to_regprocedure(
      'private.calendar_claims_due(integer, integer, integer)') is not null,
    'limits', to_regclass('private.limit_uses') is not null,
    'lanes', to_regprocedure(
      'procrastinate.aibos_enqueue_v4(text, jsonb, text, integer, integer, text, '
      'double precision)') is not null,
    'diary', exists (
      select from pg_attribute where attrelid = to_regclass('public.diary_appointments')
        and attname = 'answers' and not attisdropped),
    'diary_changes', exists (
      select from pg_attribute where attrelid = to_regclass('public.diary_appointments')
        and attname = 'by_receptionist' and not attisdropped),
    'websites', exists (
      select from pg_attribute where attrelid = to_regclass('public.knowledge_sources')
        and attname = 'address' and not attisdropped),
    'uploads', exists (
      select from pg_index where indpred is not null
        and indexrelid = to_regclass('public.knowledge_sources_sha256_key'))
  ),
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
          where m.rolname = any({{API_ROLES_ARRAY}})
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
        'unique_indexes', (
          select coalesce(jsonb_agg(jsonb_build_object(
            'name', x.relname,
            'columns', (
              select coalesce(jsonb_agg(a.attname order by k.ord), '[]'::jsonb)
              from unnest(i.indkey::int2[]) with ordinality k(n, ord)
                left join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.n
              where k.ord <= i.indnkeyatts
            )
          ) order by x.relname), '[]'::jsonb)
          from pg_index i join pg_class x on x.oid = i.indexrelid
          where i.indrelid = c.oid and i.indisunique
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
            'name', p.polname, 'cmd', p.polcmd::text,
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
             or c.relowner::regrole::text = any({{OWNED_BY_US}}))
    ) q
  ),
  'functions', (
    select coalesce(jsonb_agg(jsonb_build_object(
      'schema', n.nspname, 'name', p.proname,
      'sig', n.nspname || '.' || p.proname
        || '(' || oidvectortypes(p.proargtypes) || ')',
      'owner', p.proowner::regrole::text, 'definer', p.prosecdef,
      'owner_bypasses_rls', coalesce(
        (select r.rolbypassrls from pg_roles r where r.oid = p.proowner), false),
      'volatility', p.provolatile::text,
      'config', coalesce(to_jsonb(p.proconfig), '[]'::jsonb),
      'acl', {acl_sql("p.proacl", char_sql("f"), "p.proowner")}
    ) order by n.nspname, p.proname, oidvectortypes(p.proargtypes)), '[]'::jsonb)
    from pg_proc p join pg_namespace n on n.oid = p.pronamespace
    where {schema_filter("n")}
      and (n.nspname <> all({managed_sql()})
           or p.proowner::regrole::text = any({{OWNED_BY_US}}))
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
    where (g.rolname = any({{API_ROLES_ARRAY}})
        and m.rolname = any({{API_ROLES_ARRAY}}))
      -- T043 (security review S1): whoever the member is, into the three roles a
      -- SET ROLE can chain through to the job role and the queue role; the migration
      -- role's own row (made with the role, SET false) is not one
      or (g.rolname in ({{WORKER_LITERAL}}, {{JOB_ROLE_LITERAL}}, {{QUEUE_LITERAL}})
        and m.rolname <> 'postgres')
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


def load_facts(
    database: str,
    plant: str = "",
    job_role: str = JOB_ROLE,
    names: RoleNames | None = None,
) -> Facts:
    """The inventory of `database`. With `plant`, the SQL runs first in a transaction
    that is rolled back after the inventory was read, so the planted violation is seen
    and never kept. `job_role` is the job role's name there, `names` the four roles'
    (T043)."""
    sql = facts_sql(job_role, names)
    script = f"begin;\n{plant}\n{sql}\n{QUEUE_ACL_QUERY}\nrollback;\n"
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


def job_of(facts: Mapping[str, Any]) -> Mapping[str, Any]:
    """Which role is the job role on this database, and are T047's objects there (the
    helper exists). Facts built by hand without it describe a database before T047."""
    return facts.get("job") or {
        "role": JOB_ROLE,
        "exists": False,
        "applied": False,
        "sources": False,
        "websites": False,
        "uploads": False,
        "channels": False,
        "watch": False,
        "retention": False,
        "waitlist": False,
        "spend": False,
        "integrations": False,
        "simulation": False,
        "billing": False,
        "statements": False,
        "payments": False,
        "inbox": False,
        "channel_token": False,
        "blocks": False,
        "claims_sweep": False,
        "lanes": False,
        "limits": False,
        "diary": False,
        "diary_changes": False,
        "worker": False,
    }


def names_of(job: Mapping[str, Any]) -> RoleNames:
    """The four roles' names on this database (T043): the facts carry them; facts built
    by hand name only the job role, and the other three are the real ones."""
    given = job.get("names")
    if given:
        return RoleNames(given["api"], given["worker"], given["job"], given["queue"])
    return RoleNames()._replace(job=job["role"])


def canonical_role(name: str, job: Mapping[str, Any]) -> str:
    """`name` as the real role it stands for on this database (a stand-in's real name,
    anything else as it is)."""
    return names_of(job).canonical().get(name, name)


def actual_role(real: str, job: Mapping[str, Any]) -> str:
    """The name the real role `real` has on this database."""
    names = names_of(job)
    return {
        "aibos_api": names.api,
        "aibos_worker": names.worker,
        JOB_ROLE: names.job,
        "aibos_queue": names.queue,
    }.get(real, real)


def wanted_definers(job: Mapping[str, Any]) -> dict[str, str | tuple[str, ...]]:
    """The SECURITY DEFINER functions this database must hold, by migration applied,
    with who may execute each (a real role name, or the marker `job`). T043 (decision
    5): the three lookups moved from the API login to the worker login, and the spend
    number is the one both processes call."""
    worker = bool(job.get("worker"))
    wanted: dict[str, str | tuple[str, ...]] = dict(
        DEFINERS if job.get("channels") else DEFINERS_BASE
    )
    if job.get("channels") and worker:
        wanted[LOOKUP_SIG] = "aibos_worker"
    if job.get("spend"):
        wanted[PLATFORM_SPEND_SIG] = (
            ("aibos_api", "aibos_worker") if worker else "aibos_api"
        )
    if job.get("statements"):
        wanted[DUE_SIG] = "aibos_worker" if worker else "aibos_api"
    if job.get("payments"):
        wanted[COLLECT_SIG] = "aibos_worker" if worker else "aibos_api"
    if job.get("claims_sweep"):
        wanted[CLAIMS_DUE_SIG] = "aibos_worker"  # born after T043: the worker's only
    if job.get("lanes"):
        wanted[LANE_ENQUEUE_SIG] = ("aibos_api", "job")
        wanted[LANE_ENQUEUE_ONCE_SIG] = "job"
    if worker:
        wanted[TOKEN_SIG] = "job"
    if job.get("limits"):
        wanted.update(dict.fromkeys(LIMIT_SIGS, "authenticated"))
    if job.get("watch"):
        wanted.update(WATCH_SIGS)
    if job.get("retention"):
        wanted.update(RETENTION_SIGS)
    if job.get("waitlist"):
        wanted.update(WAITLIST_SIGS)
    return wanted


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
        owners = (OWNER, *api_reachable(names_of(job_of(facts))))
        if name not in allowed and rel["owner"] in owners:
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


def private_tables(job: Mapping[str, Any]) -> frozenset[str]:
    """The relations `private` may hold on this database (T381, T384)."""
    return (WATCH_TABLES if job.get("watch") else frozenset()) | (
        RETENTION_TABLES if job.get("retention") else frozenset()
    )


def watch_table_findings(rel: Mapping[str, Any]) -> list[str]:
    """T381, T384: a table of `private` is the owner's alone: row security forced with
    no policy, and no privilege of any other role, whole or by column."""
    name = qualified(rel)
    found: list[str] = []
    if not (rel["rls"] and rel["force"]):
        found.append(f"{name}: row security is not forced [T1]")
    if rel["owner"] != OWNER or rel["owner_members"]:
        found.append(f"{name}: a role other than {OWNER} can act as its owner [T2]")
    if rel["policies"] or rel["triggers"]:
        found.append(f"{name}: has a policy or a trigger [T5]")
    if {e[0] for e in rel["acl"]} - {OWNER} or rel["column_acl"]:
        found.append(f"{name}: a role other than {OWNER} holds a privilege [T4]")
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
        if name in private_tables(job_of(facts)):
            findings += watch_table_findings(rel)
        elif rel["kind"] == "S":
            sequences.append(rel)
        elif rel["kind"] != "r":
            findings.append(
                f"{name}: relation kind {rel['kind']!r} (view, materialized view, "
                "partitioned or foreign table) is not supported by the harness yet"
            )
        elif name == LIMITS_TABLE:
            continue  # not tenant data; pinned by `limits_table_findings` [F3]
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
    expected_insert = grant.insert or ()
    found = [
        f"{name}: authenticated holds table-level INSERT, which includes "
        f"{', '.join(grant.server_made)} [T4r]"
        for grantee, privilege, _ in rel["acl"]
        if (grantee, privilege) == ("authenticated", "INSERT")
        and grant.insert is not None
    ]
    entries = [e for e in rel["column_acl"] if e[1] != OWNER and e[1] != rel["owner"]]
    for column, grantee, privilege, grantable in entries:
        if (grantee, privilege) == ("authenticated", "UPDATE") and column in (
            grant.update
        ):
            pass
        elif (grantee, privilege) != ("authenticated", "INSERT"):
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
    if inserted != sorted(expected_insert):
        found.append(
            f"{name}: authenticated's column-level INSERT set drifted: {inserted}, "
            f"expected {sorted(expected_insert)} [T4r]"
        )
    updated = sorted(
        column
        for column, grantee, privilege, _ in entries
        if (grantee, privilege) == ("authenticated", "UPDATE")
    )
    if grant.update and updated != sorted(grant.update):
        found.append(
            f"{name}: authenticated's column-level UPDATE set drifted: {updated}, "
            f"expected {sorted(grant.update)} [T4r]"
        )
    return found


def job_column_findings(rel: Mapping[str, Any], job: Mapping[str, Any]) -> list[str]:
    """T4r for the job role: exactly the column privileges `JOB_COLUMN_GRANTS` lists for
    the table, none WITH GRANT OPTION, and (where T206's tables are applied) all of
    them."""
    name, role = qualified(rel), job["role"]
    held: dict[str, set[str]] = {}
    found: list[str] = []
    for column, grantee, privilege, grantable in rel["column_acl"]:
        if grantee != role:
            continue
        held.setdefault(privilege, set()).add(column)
        if grantable:
            found.append(
                f"{name}: the job role {role} holds {privilege} on column {column} "
                "WITH GRANT OPTION [T4r]"
            )
    allowed = JOB_COLUMN_GRANTS.get(name, {})
    for privilege, columns in sorted(held.items()):
        extra = sorted(columns - set(allowed.get(privilege, ())))
        if extra:
            found.append(
                f"{name}: the job role {role} holds {privilege} on column(s) "
                f"{', '.join(extra)}, which JOB_COLUMN_GRANTS does not list [T4r]"
            )
    if job["applied"] and job.get("sources"):
        for privilege, wanted in sorted(allowed.items()):
            if (name, privilege) in (
                T315_COLUMN_KEYS
                | T303_COLUMN_KEYS
                | T452_COLUMN_KEYS
                | T455_COLUMN_KEYS
                | T457_COLUMN_KEYS
                | T352_COLUMN_KEYS
                | T353_COLUMN_KEYS
                | T381_COLUMN_KEYS
            ):
                continue
            later = (
                *(
                    ()
                    if job.get("websites")
                    else T207_JOB_COLUMNS.get((name, privilege), ())
                ),
                *(
                    ()
                    if job.get("uploads")
                    else T378_JOB_COLUMNS.get((name, privilege), ())
                ),
            )
            missing = sorted(set(wanted) - set(later) - held.get(privilege, set()))
            if missing:
                found.append(
                    f"{name}: the job role {role} lacks {privilege} on column(s) "
                    f"{', '.join(missing)}, which JOB_COLUMN_GRANTS lists [T4r]"
                )
    for flag, keys in (
        ("channels", T315_COLUMN_KEYS),
        ("integrations", T303_COLUMN_KEYS),
        ("billing", T452_COLUMN_KEYS),
        ("statements", T455_COLUMN_KEYS),
        ("payments", T457_COLUMN_KEYS),
        ("diary", T352_COLUMN_KEYS),
        ("diary_changes", T353_COLUMN_KEYS),
        ("watch", T381_COLUMN_KEYS),
    ):
        if not (job["applied"] and job.get(flag)):
            continue
        for privilege, wanted in sorted(allowed.items()):
            if (name, privilege) not in keys:
                continue
            # T455 added a column to T452's UPDATE of a subscription: required only
            # where T455's migration is applied.
            later = (
                ()
                if job.get("statements")
                else T455_JOB_COLUMNS.get((name, privilege), ())
            ) + (
                ()
                if job.get("payments")
                else T457_JOB_COLUMNS.get((name, privilege), ())
            )
            missing = sorted(set(wanted) - set(later) - held.get(privilege, set()))
            if missing:
                found.append(
                    f"{name}: the job role {role} lacks {privilege} on column(s) "
                    f"{', '.join(missing)}, which JOB_COLUMN_GRANTS lists [T4r]"
                )
    return found


# T3b, T315 (ADR-032 decision 1): the one unique index of a tenant table that does not
# start with `business_id`: the webhook resolves a provider's account id to one
# business, so it must be unique across businesses. Pinned by table, name and columns.
GLOBAL_UNIQUE: dict[tuple[str, str], list[str]] = {
    ("public.channel_connections", "channel_connections_provider_account_key"): [
        "provider",
        "provider_account_id",
    ]
}


def unique_index_findings(rel: Mapping[str, Any]) -> list[str]:
    """T3b, for a tenant table: every unique index (a primary key included) starts with
    `business_id`. Allowed besides: on a table of `COLUMN_GRANT_TABLES`, an index on
    exactly one column that the server makes, which a user cannot name."""
    name = qualified(rel)
    server_made = (
        COLUMN_GRANT_TABLES[name].server_made if name in COLUMN_GRANT_TABLES else ()
    )
    return [
        f"{name}: unique index {index['name']} starts with "
        f"{index['columns'][0] if index['columns'] else None}, not business_id, "
        'so an id held in another business could answer "taken" [T3b]'
        for index in rel["unique_indexes"]
        if index["columns"][:1] != ["business_id"]
        and not (len(index["columns"]) == 1 and index["columns"][0] in server_made)
        and GLOBAL_UNIQUE.get((name, index["name"])) != index["columns"]
    ]


def squeeze(clause: str | None) -> str | None:
    """A policy expression with its whitespace squeezed: `pg_get_expr` breaks a subquery
    over several lines."""
    return None if clause is None else re.sub(r"\s+", " ", clause).strip()


def policy_has_the_expected_shape(table: str, policy: Mapping[str, Any]) -> bool:
    """T5, the positive half, for a user policy: pinned literally if it is one of the
    few that differ, otherwise every clause it has is the membership expression (and it
    has one)."""
    qual, check = squeeze(policy["qual"]), squeeze(policy["check"])
    pinned = PINNED_POLICIES.get((table, policy["name"]))
    if pinned is not None:
        return (policy.get("cmd"), qual, check) == pinned
    clauses = [clause for clause in (qual, check) if clause is not None]
    return bool(clauses) and all(clause == MEMBERSHIP for clause in clauses)


def job_allowed(name: str, job: Mapping[str, Any]) -> set[str]:
    """The privileges the job role may hold on `name`: `JOB_GRANTS`, less what T043 took
    away where its migrations are applied (the owner's D7: the sealed-token table is
    reached through `private.job_channel_token`, never read by the job role)."""
    allowed = set(JOB_GRANTS.get(name, ()))
    if job.get("worker"):
        allowed -= set(JOB_GRANTS_T318.get(name, ()))
    return allowed


def tenant_findings(
    rel: Mapping[str, Any], job: Mapping[str, Any] | None = None
) -> list[str]:
    """T1 to T6 for one tenant table. `job` is `facts["job"]`: the job role's name, and
    whether T047's objects are applied (then `JOB_GRANTS` is required, not only
    allowed)."""
    job = job or job_of({})
    job_role = job["role"]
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
    # T3b
    found += unique_index_findings(rel)
    # T4
    for grantee, privilege, grantable in rel["acl"]:
        if grantee == rel["owner"] or grantee == OWNER:
            continue
        if grantee == job_role:
            if privilege not in job_allowed(name, job):
                found.append(f"{name}: {grantee} holds {privilege} [T4]")
        elif grantee != "authenticated":
            found.append(f"{name}: {grantee} holds {privilege} [T4]")
        elif privilege not in USER_PRIVILEGES:
            found.append(
                f"{name}: authenticated holds {privilege}, which skips RLS [T4]"
            )
        if grantable:
            found.append(f"{name}: {grantee} holds {privilege} WITH GRANT OPTION [T4]")
    if job["applied"]:
        held = {
            privilege for grantee, privilege, _ in rel["acl"] if grantee == job_role
        }
        found += [
            f"{name}: the job role {job_role} lacks {privilege}, which JOB_GRANTS "
            "lists [T4]"
            for privilege in sorted(
                set(
                    (JOB_GRANTS_T206 if job.get("sources") else JOB_GRANTS_T047).get(
                        name, ()
                    )
                )
                | set(JOB_GRANTS_T315.get(name, ()) if job.get("channels") else ())
                | set(JOB_GRANTS_T303.get(name, ()) if job.get("integrations") else ())
                | set(JOB_GRANTS_T306.get(name, ()) if job.get("simulation") else ())
                | set(JOB_GRANTS_T452.get(name, ()) if job.get("billing") else ())
                | set(JOB_GRANTS_T455.get(name, ()) if job.get("statements") else ())
                | set(JOB_GRANTS_T457.get(name, ()) if job.get("payments") else ())
                | set(JOB_GRANTS_T309.get(name, ()) if job.get("inbox") else ())
                | set(
                    JOB_GRANTS_T318.get(name, ())
                    if job.get("channel_token") and not job.get("worker")
                    else ()
                )
                | set(JOB_GRANTS_T321.get(name, ()) if job.get("blocks") else ())
                | set(JOB_GRANTS_T331.get(name, ()) if job.get("claims_sweep") else ())
                | set(JOB_GRANTS_T352.get(name, ()) if job.get("diary") else ())
            )
            if privilege not in held
        ]
    # The job role's column grants are read against `JOB_COLUMN_GRANTS`; what is left is
    # the users' (and everyone else's) and follows the older rules.
    found += job_column_findings(rel, job)
    users = {
        **rel,
        "column_acl": [e for e in rel["column_acl"] if e[1] != job_role],
    }
    granted = COLUMN_GRANT_TABLES | (
        RETENTION_COLUMN_GRANTS if job.get("retention") else {}
    )
    if name in granted:
        found += column_grant_findings(users, granted[name])
    elif users["column_acl"]:
        columns = sorted({entry[0] for entry in users["column_acl"]})
        found.append(f"{name}: column-level grants on {', '.join(columns)} [T4]")
    # T4a
    if name in APPEND_ONLY:
        found += [
            f"{name}: authenticated holds {privilege}, but the table is append-only "
            "[T4a]"
            for grantee, privilege, _ in rel["acl"]
            if grantee == "authenticated" and privilege in ("UPDATE", "DELETE")
        ]
        found += [
            f"{name}: authenticated holds UPDATE on column {column}, but the table is "
            "append-only [T4a]"
            for column, grantee, privilege, _ in rel["column_acl"]
            if grantee == "authenticated" and privilege == "UPDATE"
        ]
    # T5
    key = TENANT_ROOT_KEY if name == TENANT_ROOT else "business_id"
    for policy in rel["policies"]:
        label = f"{name}: policy {policy['name']}"
        clauses = [c for c in (policy["qual"], policy["check"]) if c is not None]
        # T5a first: it holds for a job policy too (a job's UPDATE policy on an
        # append-only table is as much a finding as a user's).
        if name in APPEND_ONLY and policy.get("cmd") in CHANGING_POLICY_COMMANDS:
            found.append(
                f"{label} lets rows change, but the table is append-only [T5a]"
            )
        if policy["roles"] == [job_role]:
            # A job policy has exactly one shape: nothing else is read as a job's
            # business (no auth.uid(), no request.jwt, no raw aibos.job_ setting).
            shape = JOB_POLICY_EXPRESSION.format(key=key)
            narrowed = (
                JOB_NARROWED
                if job.get("worker")
                else {**JOB_NARROWED, **JOB_NARROWED_BEFORE_T043}
            ).get((name, policy["name"]))
            if narrowed is not None:
                if (
                    policy.get("cmd"),
                    squeeze(policy["qual"]),
                    squeeze(policy["check"]),
                ) != narrowed:
                    found.append(
                        f"{label} is not the narrowed job policy pinned in "
                        "JOB_NARROWED [T5]"
                    )
            elif not clauses or any(clause != shape for clause in clauses):
                found.append(
                    f"{label} is a job policy that is not exactly `{key} = (select "
                    "private.job_business_id())` [T5]"
                )
            continue
        if policy["roles"] != ["authenticated"]:
            found.append(
                f"{label} applies to {policy['roles']}, not exactly authenticated or "
                f"exactly the job role [T5]"
            )
        elif re.search(r"job_business_id|aibos\.job_", " ".join(clauses)):
            # Any role can set these settings, so a user policy keyed on them is a hole.
            found.append(
                f"{label} names the job helper or an aibos.job_ setting, which any "
                "role can set [T5]"
            )
        elif not policy_has_the_expected_shape(name, policy):
            found.append(
                f"{label} is not the membership shape, and is not one of the pinned "
                "policies [T5]"
            )
        if any(is_literal_true(c) for c in clauses):
            found.append(f"{label} is the literal true [T5]")
        text = " ".join(clauses)
        if len(AUTH_UID.findall(text)) != text.count(WRAPPED_UID):
            found.append(f"{label} calls auth.uid() outside (select auth.uid()) [T5]")
        if re.search(r"email|phone", text, re.IGNORECASE):
            found.append(f"{label} authorizes on email or phone [T5]")
    if name in PINNED_POLICY_SETS:
        found += [
            f"{name}: policy {policy['name']} is not one of the pinned policies "
            f"{sorted(PINNED_POLICY_SETS[name])} [T5]"
            for policy in rel["policies"]
            if policy["roles"] != [job_role]
            and policy["name"] not in PINNED_POLICY_SETS[name]
        ]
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


def helper_findings(function: Mapping[str, Any], job: Mapping[str, Any]) -> list[str]:
    """F3 for `private.job_business_id()`: an invoker (it reads only the caller's own
    settings), `stable`, `search_path=""`, owned by `postgres`, executable by exactly
    `postgres` and the job role."""
    sig = function["sig"]
    found: list[str] = []
    if function["definer"]:
        found.append(f"{sig}: is a SECURITY DEFINER function [F3]")
    if function["volatility"] != "s":
        found.append(f"{sig}: is not stable ({function['volatility']}) [F3]")
    if function["config"] != ['search_path=""']:
        found.append(f'{sig}: search_path is {function["config"]}, not "" [F3]')
    if function["owner"] != OWNER:
        found.append(f"{sig}: owner is {function['owner']} [F3]")
    expected = {(OWNER, "EXECUTE"), (job["role"], "EXECUTE")}
    entries = {(e[0], e[1]) for e in function["acl"]}
    if entries != expected:
        found.append(
            f"{sig}: ACL is {sorted(entries)}, expected {sorted(expected)} [F3]"
        )
    found += [
        f"{sig}: {grantee} holds {privilege} WITH GRANT OPTION [F3]"
        for grantee, privilege, grantable in function["acl"]
        if grantable and grantee != function["owner"]
    ]
    return found


def limits_table_findings(relation: Mapping[str, Any]) -> list[str]:
    """F3 for `private.limit_uses` (T383): these columns and no others, owned by
    `postgres`, RLS forced, no policy, no grant of any kind and no trigger. Only its
    three functions reach it."""
    name = qualified(relation)
    found: list[str] = []
    if relation["columns"] != LIMITS_COLUMNS:
        found.append(f"{name}: columns are {', '.join(relation['columns'])} [F3]")
    if relation["owner"] != OWNER:
        found.append(f"{name}: owner is {relation['owner']} [F3]")
    if relation["owner_members"]:
        found.append(
            f"{name}: {', '.join(relation['owner_members'])} can act as its owner [F3]"
        )
    if not relation["rls"]:
        found.append(f"{name}: row-level security is off [F3]")
    if not relation["force"]:
        found.append(f"{name}: FORCE ROW LEVEL SECURITY is off [F3]")
    found += [f"{name}: has the policy {p['name']} [F3]" for p in relation["policies"]]
    found += [
        f"{name}: {grantee} holds {privilege} [F3]"
        for grantee, privilege, _ in relation["acl"]
        if grantee != OWNER
    ]
    found += [
        f"{name}: {grantee} holds {privilege} on {column} [F3]"
        for column, grantee, privilege, _ in relation["column_acl"]
    ]
    if relation["triggers"]:
        found.append(f"{name}: has user trigger(s) [F3]")
    return found


def function_findings(facts: Facts) -> list[str]:
    functions = facts["functions"]
    job = job_of(facts)
    found: list[str] = []
    wanted = wanted_definers(job)
    # F1: every definer we can see (our schemas, and any owned by postgres elsewhere).
    # The job helper is not one, and F3 reports it if it is.
    definers = {f["sig"] for f in functions if f["definer"]}
    found += [
        f"{sig}: SECURITY DEFINER function that is not on the allowed list [F1]"
        for sig in sorted(definers - set(wanted) - {HELPER_SIG})
    ]
    found += [
        f"{sig}: the expected SECURITY DEFINER function is missing [F1]"
        for sig in sorted(set(wanted) - definers)
    ]
    # F2 (the two are outside `public` by F3, which covers every function in it)
    for function in functions:
        sig = function["sig"]
        if sig not in wanted:
            continue
        if function["config"] != ['search_path=""']:
            found.append(f'{sig}: search_path is {function["config"]}, not "" [F2]')
        if function["owner"] != OWNER:
            found.append(f"{sig}: owner is {function['owner']} [F2]")
        if sig == PLATFORM_SPEND_SIG and not function["owner_bypasses_rls"]:
            # the one number crosses every business only because its owner bypasses
            # row security; an owner that does not would make it read 0 and the cap
            # silently never trip (T323 review S5)
            found.append(
                f"{sig}: the owner does not bypass row security, so the sum would "
                "read 0 and the platform cap never trip [F2]"
            )
        if sig == TOKEN_SIG and not function["owner_bypasses_rls"]:
            # the table is forced; an owner that does not bypass would answer no row
            # for every business and the worker would send nothing, silently (T043)
            found.append(
                f"{sig}: the owner does not bypass row security, so no token would "
                "ever be read [F2]"
            )
        if sig in LIMIT_SIGS and not function["owner_bypasses_rls"]:
            # the table is forced with no policy: such an owner could not count
            found.append(
                f"{sig}: the owner does not bypass row security, so no limit could "
                "be counted [F2]"
            )
        who = wanted[sig]
        grantees = (who,) if isinstance(who, str) else who
        expected = {(OWNER, "EXECUTE")} | {
            (job["role"] if g == "job" else actual_role(g, job), "EXECUTE")
            for g in grantees
        }
        if job["applied"] and sig == "procrastinate.aibos_enqueue_v1(text, jsonb)":
            expected.add((job["role"], "EXECUTE"))  # T047, owner decision Q5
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
        elif schema == "private" and sig == HELPER_SIG:
            found += helper_findings(function, job)
        elif schema == "private" and sig not in wanted:
            found.append(
                f"{sig}: private holds only is_business_member and job_business_id [F3]"
            )
    for rel in facts["relations"]:
        if rel["schema"] != "private":
            continue
        if qualified(rel) == LIMITS_TABLE and job.get("limits"):
            found += limits_table_findings(rel)
        elif qualified(rel) not in private_tables(job):
            found.append(f"{qualified(rel)}: private holds no relation [F3]")
    if job.get("limits") and LIMITS_TABLE not in map(qualified, facts["relations"]):
        found.append(f"{LIMITS_TABLE}: the expected table is missing [F3]")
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
            if job_of(facts)["applied"]:
                expected.add((job_of(facts)["role"], "USAGE"))  # T047: the helper
            if job_of(facts).get("channels"):
                # T315: the webhook's lookup, and T323's spend number: the API login
                expected.add((actual_role("aibos_api", job_of(facts)), "USAGE"))
            if job_of(facts).get("worker"):
                # T043: the worker's own lookups run as the login, before a role switch
                expected.add((actual_role("aibos_worker", job_of(facts)), "USAGE"))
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
    """S9. `grant authenticated to anon` gives `anon` everything `authenticated` has.
    The four roles of the design are read under their canonical names, whatever they are
    called on this database (a stand-in in mode B). T043: where its migrations are
    applied the API login holds `authenticated` and nothing else, and the worker login
    holds exactly the job role and the queue role (all three must be there); before,
    the API login held the two."""
    job = job_of(facts)
    allowed = MEMBERSHIPS_ALLOWED if job.get("worker") else MEMBERSHIPS_BEFORE_T043
    seen = {
        (canonical_role(role, job), canonical_role(member, job))
        for role, member in map(tuple, facts["memberships"])
    }
    found = [
        f"{member} is a member of {role}: not on the pinned list [S9]"
        for role, member in sorted(seen)
        if (role, member) not in allowed
    ]
    if job.get("worker"):
        found += [
            f"{member} is not a member of {role}: required [S9]"
            for role, member in sorted(MEMBERSHIPS_REQUIRED_T043 - seen)
        ]
    return found


# --- queue rule Q -------------------------------------------------------------------


def queue_findings(facts: Facts, queue_target: QueueTarget) -> list[str]:
    """Rule Q. The queue's ACL is read against the role names on this database: the
    queue role and the API login (T043: stand-ins in mode B)."""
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
    job_role = job_of(facts)["role"]
    names = names_of(job_of(facts))
    target = replace(queue_target, queue_role=names.queue, api_role=names.api)
    found += [
        f"{violation} [Q]"
        for entry in facts["queue_acl"]
        if (violation := acl_violation(target, *entry, job_role=job_role)) is not None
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
            *self.window_findings(),
        ]

    def window_findings(self) -> list[str]:
        """QA 6. Every T043 expectation relaxes to the pre-T043 rule while the
        sealed-token function is missing (`real` until the merge window). Where T043
        must be applied (CI, or REQUIRE_WORKER_LOGIN) the relaxation is the finding."""
        if worker_login_required() and not job_of(self.facts).get("worker"):
            return [f"{T043_ABSENT} (CI or REQUIRE_WORKER_LOGIN is set) [S9]"]
        return []

    def classification_findings(self) -> list[str]:
        return [
            *self.tolerance_findings,
            *schema_findings(self.facts),
            *managed_findings(self.facts, self.target_name),
            *self.classified.findings,
        ]

    def tenant_rule_findings(self) -> list[str]:
        return [
            *[
                f
                for rel in self.classified.tenant
                for f in tenant_findings(rel, job_of(self.facts))
            ],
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


def take_inventory(
    target: Target,
    job_role: str = JOB_ROLE,
    plant: str = "",
    names: RoleNames | None = None,
) -> Inventory:
    return inventory_from(
        target.name, load_facts(target.database, plant, job_role=job_role, names=names)
    )


# --- tests: the self-check on both targets -------------------------------------------


def test_the_schema_self_check_finds_nothing(
    target: Target,
    registry_names: dict[str, frozenset[str]],
    job_role: str,
    role_names: RoleNames,
) -> None:
    t383_applied(target.database)  # fails where T383 is required and absent
    inventory = take_inventory(target, job_role, names=role_names)
    print(inventory.report())
    assert inventory.findings(registry_names) == []
    # The tenant tables are whatever the registry says (a new tenant table needs only
    # its registry entry). The queue set is a literal: a new queue table is a change to
    # rule Q.
    # A table the registry declares absent from this target is left out only while it
    # really is not there (`real` before a merge window); once it is there, as on CI's
    # fresh stack, it must be classified like any other (the same rule as
    # `everything_of`). A declared-absent table that is missing fails under CI, in the
    # session's own check (`DECLARED_ABSENT`).
    registered = {
        t
        for t, absent in registry_names.items()
        if target.name not in absent
        or target.sql(f"select to_regclass('{t}') is not null") == ["t"]
    }
    assert {qualified(r) for r in inventory.classified.tenant} == registered
    assert {qualified(r) for r in inventory.classified.queue} == QUEUE_TABLES
    assert DROPPED_SCHEMA not in {s["name"] for s in inventory.facts["schemas"]}


def test_the_relaxation_before_t043_is_a_finding_where_t043_is_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """QA 6: the pre-T043 rules (the API login may hold the job and queue roles, the
    token table may be selected, no kind limit) are read only where the function is
    missing; under CI or REQUIRE_WORKER_LOGIN that state is a finding of its own."""
    inventory = Inventory(
        "real",
        {"job": job_facts(worker=False)},
        Classified([], [], [], []),
        [],
        [],
    )
    for flag in ("CI", "REQUIRE_WORKER_LOGIN"):
        monkeypatch.delenv("CI", raising=False)
        monkeypatch.delenv("REQUIRE_WORKER_LOGIN", raising=False)
        assert inventory.window_findings() == []
        monkeypatch.setenv(flag, "1")
        assert [f for f in inventory.window_findings() if "[S9]" in f]
    monkeypatch.setenv("CI", "1")
    applied = replace(inventory, facts={"job": job_facts(worker=True)})
    assert applied.window_findings() == []


def test_every_relation_in_our_schemas_is_classified(
    target: Target, job_role: str, role_names: RoleNames
) -> None:
    inventory = take_inventory(target, job_role, names=role_names)
    assert inventory.classification_findings() == []


def test_every_tenant_table_follows_the_tenant_rules(
    target: Target, job_role: str, role_names: RoleNames
) -> None:
    inventory = take_inventory(target, job_role, names=role_names)
    assert inventory.classified.tenant, "no tenant table found: the classifier is blind"
    assert inventory.tenant_rule_findings() == []


def test_every_tenant_table_has_an_isolation_case(
    target: Target,
    registry_names: dict[str, frozenset[str]],
    job_role: str,
    role_names: RoleNames,
) -> None:
    inventory = take_inventory(target, job_role, names=role_names)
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


def test_the_definer_functions_are_exactly_the_expected(
    target: Target, job_role: str, role_names: RoleNames
) -> None:
    facts = take_inventory(target, job_role, names=role_names).facts
    definers = sorted(f["sig"] for f in facts["functions"] if f["definer"])
    wanted = wanted_definers(facts["job"])
    assert definers == sorted(wanted)
    assert [f for f in function_findings(facts) if "[F1]" in f or "[F2]" in f] == []


def test_public_and_private_hold_no_other_function(
    target: Target, job_role: str, role_names: RoleNames
) -> None:
    facts = take_inventory(target, job_role, names=role_names).facts
    found = {(f["schema"], f["sig"]) for f in facts["functions"]}
    assert not [s for s, _ in found if s == "public"]
    # The membership helper, and (where T047 is applied) the job helper.
    expected = {"private.is_business_member(uuid)"}
    if facts["job"]["applied"]:
        expected.add(HELPER_SIG)
    if facts["job"].get("channels"):
        expected.add(LOOKUP_SIG)
    if facts["job"].get("spend"):
        expected.add(PLATFORM_SPEND_SIG)
    if facts["job"].get("statements"):
        expected.add(DUE_SIG)
    if facts["job"].get("payments"):
        expected.add(COLLECT_SIG)
    if facts["job"].get("claims_sweep"):
        expected.add(CLAIMS_DUE_SIG)
    if facts["job"].get("worker"):
        expected.add(TOKEN_SIG)  # T043: the job role's sealed-token read
    if facts["job"].get("limits"):
        expected.update(LIMIT_SIGS)
    if facts["job"].get("watch"):
        expected |= set(WATCH_SIGS)
    if facts["job"].get("retention"):
        expected |= set(RETENTION_SIGS)
    if facts["job"].get("waitlist"):
        expected |= set(WAITLIST_SIGS)
    assert {sig for s, sig in found if s == "private"} == expected
    assert [f for f in function_findings(facts) if "[F3]" in f] == []


def test_the_queue_schema_is_not_tenant_data_and_its_acls_match_t019(
    target: Target, job_role: str, role_names: RoleNames
) -> None:
    inventory = take_inventory(target, job_role, names=role_names)
    assert {qualified(r) for r in inventory.classified.queue} == QUEUE_TABLES
    assert inventory.queue_rule_findings() == []
    # Not vacuous: the ACL query saw the real grants of the queue roles.
    grantees = {entry[2] for entry in inventory.facts["queue_acl"]}
    assert {role_names.queue, role_names.api} <= grantees
    # T043: the worker login holds nothing of its own here; it reaches the queue as the
    # queue role it may become.
    assert role_names.worker not in grantees


def test_no_role_setting_for_aibos_api_aibos_queue_or_aibos_job() -> None:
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
    monkeypatch: pytest.MonkeyPatch,
    throwaway_db: str,
    throwaway_principal: JobPrincipal,
) -> None:
    monkeypatch.delenv("CI", raising=False)
    name = f"aibos_jobs_test_{uuid.uuid4().hex}"
    found = inventory_from(
        "throwaway",
        load_facts(
            throwaway_db,
            f"create schema {name};",
            throwaway_principal.role,
            throwaway_principal.names,
        ),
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
    "platform spend definer made invoker": (
        "alter function private.platform_llm_spend(int, numeric) security invoker;",
        (
            "private.platform_llm_spend(integer, numeric): the expected "
            "SECURITY DEFINER function is missing [F1]"
        ),
    ),
    "platform spend owner without bypassrls": (
        (
            "create role {owner} nologin; grant {owner} to postgres; "
            "grant create on schema private to {owner}; "
            "alter function private.platform_llm_spend(int, numeric) owner to {owner};"
        ),
        "the owner does not bypass row security, so the sum would read 0",
    ),
    "sealed-token function owner without bypassrls": (
        (
            "create role {owner} nologin; grant {owner} to postgres; "
            "grant create on schema private to {owner}; "
            "alter function private.job_channel_token(uuid, uuid, text) "
            "owner to {owner};"
        ),
        "the owner does not bypass row security, so no token would ever be read",
    ),
    "platform spend executable by authenticated": (
        (
            "grant execute on function private.platform_llm_spend(int, numeric) "
            "to authenticated;"
        ),
        "private.platform_llm_spend(integer, numeric): ACL is",
    ),
    "platform spend with a search_path": (
        (
            "alter function private.platform_llm_spend(int, numeric) "
            "set search_path = public;"
        ),
        "private.platform_llm_spend(integer, numeric): search_path is",
    ),
    "usage on private to anon": (
        "grant usage on schema private to anon;",
        "schema private: ACL is",
    ),
    "relation in private": (
        "create table private.t009_r (x int);",
        "private.t009_r: private holds no relation [F3]",
    ),
    "a grant on the limits table": (
        "grant select on private.limit_uses to authenticated;",
        "private.limit_uses: authenticated holds SELECT [F3]",
    ),
    "a column grant on the limits table": (
        "grant select (subject_id) on private.limit_uses to anon;",
        "private.limit_uses: anon holds SELECT on subject_id [F3]",
    ),
    "a policy on the limits table": (
        (
            "create policy t009_p on private.limit_uses for select to authenticated "
            "using (true);"
        ),
        "private.limit_uses: has the policy t009_p [F3]",
    ),
    "a column more on the limits table": (
        "alter table private.limit_uses add column note text;",
        "private.limit_uses: columns are id, kind, subject_id, expires_at, note [F3]",
    ),
    "the limits table not forced": (
        "alter table private.limit_uses no force row level security;",
        "private.limit_uses: FORCE ROW LEVEL SECURITY is off [F3]",
    ),
    "a limit function for another role": (
        "grant execute on function private.leave_place(uuid) to anon;",
        "private.leave_place(uuid): ACL is",
    ),
    "invoker function in private": (
        "create function private.t009_f() returns int language sql as 'select 1';",
        (
            "private.t009_f(): private holds only is_business_member and "
            "job_business_id [F3]"
        ),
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
        # the API login is `aibos_api`, or the run's stand-in (T043 mode B): the two
        # always-real members are the stable part of the line
        "authenticated, authenticator",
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
            # T303's migration makes `extensions` (for btree_gist) on the throwaway too.
            "create schema if not exists extensions; "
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
    "owner of the job helper changed": (
        (
            "create role {owner} nologin; grant {owner} to postgres; "
            "grant create on schema private to {owner}; "
            "alter function private.job_business_id() owner to {owner};"
        ),
        "private.job_business_id(): owner is {owner} [F3]",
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
    "primary key on id alone (review S1)": (
        (
            "alter table public.faqs drop constraint faqs_pkey; "
            "alter table public.faqs add primary key (id);"
        ),
        "public.faqs: unique index faqs_pkey starts with id, not business_id",
    ),
    "membership between api roles": (
        "grant authenticated to anon;",
        "anon is a member of authenticated: not on the pinned list [S9]",
    ),
}


# T047: each plant gives exactly one finding (the baseline has none). `{job}` and
# `{login}` are the throwaway database's job role and login (mode B) or the real pair.
JOB_POLICY = (
    "create policy t047_p on public.business_members for select to {to} "
    "using ({using});"
)
JOB_PLANTS: dict[str, tuple[str, str | tuple[str, ...]]] = {
    "job: INSERT on businesses": (
        "grant insert on public.businesses to {job};",
        "public.businesses: {job} holds INSERT [T4]",
    ),
    "job: SELECT on business_members": (
        "grant select on public.business_members to {job};",
        "public.business_members: {job} holds SELECT [T4]",
    ),
    "worker login: SELECT on businesses": (
        "grant select on public.businesses to {login};",
        "public.businesses: {login} holds SELECT [T4]",
    ),
    "watch: a table granted to the worker": (
        "grant select on private.watch_incidents to {worker};",
        "private.watch_incidents: a role other than postgres holds a privilege [T4]",
    ),
    "watch: the health function given to the worker": (
        (
            "grant execute on function private.service_health(integer, integer) "
            "to {worker};"
        ),
        "private.service_health(integer, integer): ACL is",
    ),
    "retention: the switch granted to the job role": (
        "grant insert on private.retention_switch to {job};",
        "private.retention_switch: a role other than postgres holds a privilege [T4]",
    ),
    "retention: erasing one customer given to the job role": (
        (
            "grant execute on function "
            "private.erase_customer(uuid, uuid, text, boolean) to {job};"
        ),
        "private.erase_customer(uuid, uuid, text, boolean): ACL is",
    ),
    "retention: a salon's deletion given to the worker": (
        (
            "grant execute on function private.retention_delete(text, jsonb, integer) "
            "to {worker};"
        ),
        "private.retention_delete(text, jsonb, integer): ACL is",
    ),
    "retention: a DELETE for the job role": (
        "grant delete on public.conversations to {job};",
        "public.conversations: {job} holds DELETE [T4]",
    ),
    "job: UPDATE of a connection's status": (
        "grant update (status) on public.channel_connections to {job};",
        (
            "public.channel_connections: the job role {job} holds UPDATE on column(s) "
            "status, which JOB_COLUMN_GRANTS does not list [T4r]"
        ),
    ),
    "job: SELECT on businesses revoked": (
        "revoke select on public.businesses from {job};",
        "the job role {job} lacks SELECT, which JOB_GRANTS lists [T4]",
    ),
    "job policy using true": (
        JOB_POLICY.format(to="{job}", using="true"),
        "policy t047_p is a job policy that is not exactly",
    ),
    "policy to authenticated and the job role": (
        JOB_POLICY.format(
            to="authenticated, {job}", using="user_id = (select auth.uid())"
        ),
        (
            "policy t047_p applies to",
            "public.business_members: policy t047_p is not one of the pinned policies",
        ),
    ),
    "job policy keyed on auth.uid()": (
        JOB_POLICY.format(to="{job}", using="user_id = (select auth.uid())"),
        "policy t047_p is a job policy that is not exactly",
    ),
    "job policy keyed on a raw setting": (
        JOB_POLICY.format(
            to="{job}",
            using=(
                "business_id = (select current_setting('aibos.job_business_id')::uuid)"
            ),
        ),
        "policy t047_p is a job policy that is not exactly",
    ),
    "user policy that names the helper": (
        JOB_POLICY.format(
            to="authenticated",
            using="user_id = (select auth.uid()) and private.job_business_id() is null",
        ),
        (
            "policy t047_p names the job helper or an aibos.job_ setting",
            "public.business_members: policy t047_p is not one of the pinned policies",
        ),
    ),
    "user policy that names a job setting": (
        JOB_POLICY.format(
            to="authenticated",
            using=(
                "user_id = (select auth.uid()) "
                "and current_setting('aibos.job_xact', true) is null"
            ),
        ),
        (
            "policy t047_p names the job helper or an aibos.job_ setting",
            "public.business_members: policy t047_p is not one of the pinned policies",
        ),
    ),
    "helper made a definer": (
        "alter function private.job_business_id() security definer;",
        "private.job_business_id(): is a SECURITY DEFINER function [F3]",
    ),
    "helper made volatile": (
        "alter function private.job_business_id() volatile;",
        "private.job_business_id(): is not stable (v) [F3]",
    ),
    "helper search_path reset": (
        "alter function private.job_business_id() reset search_path;",
        "private.job_business_id(): search_path is []",
    ),
    "helper executable by authenticated": (
        "grant execute on function private.job_business_id() to authenticated;",
        "private.job_business_id(): ACL is",
    ),
    "CREATE on private to the job role": (
        "grant create on schema private to {job};",
        "schema private: ACL is",
    ),
    "job role may read the queue table": (
        "grant select on procrastinate.procrastinate_jobs to {job};",
        "{job} holds SELECT on table procrastinate_jobs [Q]",
    ),
    "job role may call a library function": (
        (
            "grant execute on function procrastinate.procrastinate_defer_jobs_v2("
            "procrastinate.procrastinate_job_to_defer_v2[]) to {job};"
        ),
        "{job} holds EXECUTE on function procrastinate_defer_jobs_v2 [Q]",
    ),
    "enqueue function not executable by the job role": (
        (
            "revoke execute on function procrastinate.aibos_enqueue_v1(text, jsonb) "
            "from {job};"
        ),
        "procrastinate.aibos_enqueue_v1(text, jsonb): ACL is",
    ),
    "helper made grantable to the job role": (
        (
            "grant execute on function private.job_business_id() to {job} "
            "with grant option;"
        ),
        "private.job_business_id(): {job} holds EXECUTE WITH GRANT OPTION [F3]",
    ),
    "helper not executable by the job role": (
        "revoke execute on function private.job_business_id() from {job};",
        "private.job_business_id(): ACL is",
    ),
    "job role made a member of authenticated": (
        "grant authenticated to {job};",
        "aibos_job is a member of authenticated: not on the pinned list [S9]",
    ),
    # --- T043 (ADR-044, criterion 4): the worker login, the API login's loss of the
    # --- switch and of the three lookups, and the sealed-token function (owner's D7)
    "proposals insert policy without the kind limit": (
        (
            "alter policy proposals_insert_job on public.proposals with check ("
            "business_id = (select private.job_business_id()) "
            "and source in ('file', 'website') and kind <> 'configuration' "
            "and status = 'proposed' and created_by is null and decided_by is null "
            "and before is null and after is null);"
        ),
        (
            "public.proposals: policy proposals_insert_job is not the narrowed job "
            "policy pinned in JOB_NARROWED [T5]"
        ),
    ),
    "proposals insert policy with a sixth kind": (
        (
            "alter policy proposals_insert_job on public.proposals with check ("
            "business_id = (select private.job_business_id()) "
            "and source in ('file', 'website') "
            "and kind in ('service', 'hours', 'policy', 'employee', 'faq', 'location') "
            "and status = 'proposed' and created_by is null and decided_by is null "
            "and before is null and after is null);"
        ),
        (
            "public.proposals: policy proposals_insert_job is not the narrowed job "
            "policy pinned in JOB_NARROWED [T5]"
        ),
    ),
    "a stranger role granted the worker role": (
        "create role t043z_plant nologin; grant {worker} to t043z_plant with set true;",
        "t043z_plant is a member of aibos_worker: not on the pinned list [S9]",
    ),
    "a stranger role granted the job role": (
        "create role t043z_plant nologin; grant {job} to t043z_plant with set true;",
        "t043z_plant is a member of aibos_job: not on the pinned list [S9]",
    ),
    "a stranger role granted the queue role": (
        "create role t043z_plant nologin; grant {queue} to t043z_plant with set true;",
        "t043z_plant is a member of aibos_queue: not on the pinned list [S9]",
    ),
    "worker login: UPDATE on a tenant table": (
        "grant update on public.faqs to {worker};",
        "public.faqs: {worker} holds UPDATE [T4]",
    ),
    "API login: SELECT on businesses": (
        "grant select on public.businesses to {api};",
        "public.businesses: {api} holds SELECT [T4]",
    ),
    "API login may become the job role": (
        "grant {job} to {api} with set true;",
        "aibos_api is a member of aibos_job: not on the pinned list [S9]",
    ),
    "API login may become the queue role": (
        "grant {queue} to {api} with set true;",
        "aibos_api is a member of aibos_queue: not on the pinned list [S9]",
    ),
    "worker login made a member of authenticated": (
        "grant authenticated to {worker};",
        "aibos_worker is a member of authenticated: not on the pinned list [S9]",
    ),
    "worker login lost the queue role": (
        "revoke {queue} from {worker};",
        "aibos_worker is not a member of aibos_queue: required [S9]",
    ),
    "worker login lost the job role": (
        "revoke {job} from {worker};",
        "aibos_worker is not a member of aibos_job: required [S9]",
    ),
    "API login regained the period close's lookup": (
        "grant execute on function private.billing_due_businesses(integer) to {api};",
        "private.billing_due_businesses(integer): ACL is",
    ),
    "API login regained the webhook's lookup": (
        (
            "grant execute on function private.channel_connection_for_webhook("
            "text, text) to {api};"
        ),
        "private.channel_connection_for_webhook(text, text): ACL is",
    ),
    "worker login lost the claims sweep's lookup": (
        (
            "revoke execute on function private.calendar_claims_due(integer, integer, "
            "integer) from {worker};"
        ),
        "private.calendar_claims_due(integer, integer, integer): ACL is",
    ),
    "API login gained the claims sweep's lookup": (
        (
            "grant execute on function private.calendar_claims_due(integer, integer, "
            "integer) to {api};"
        ),
        "private.calendar_claims_due(integer, integer, integer): ACL is",
    ),
    "worker login lost the collection's lookup": (
        (
            "revoke execute on function private.billing_collect_due(integer) "
            "from {worker};"
        ),
        "private.billing_collect_due(integer): ACL is",
    ),
    "API login lost the spend number": (
        (
            "revoke execute on function private.platform_llm_spend(integer, numeric) "
            "from {api};"
        ),
        "private.platform_llm_spend(integer, numeric): ACL is",
    ),
    "worker login lost the spend number": (
        (
            "revoke execute on function private.platform_llm_spend(integer, numeric) "
            "from {worker};"
        ),
        "private.platform_llm_spend(integer, numeric): ACL is",
    ),
    "worker login lost USAGE on private": (
        "revoke usage on schema private from {worker};",
        "schema private: ACL is",
    ),
    "API login may queue a delayed job in a lane": (
        f"grant execute on function {LANE_ENQUEUE_ONCE_SIG} to {{api}};",
        (
            f"{LANE_ENQUEUE_ONCE_SIG}: ACL is",
            "{api} holds EXECUTE on function aibos_enqueue_v4 [Q]",
        ),
    ),
    "job role lost the lane enqueue": (
        f"revoke execute on function {LANE_ENQUEUE_SIG} from {{job}};",
        f"{LANE_ENQUEUE_SIG}: ACL is",
    ),
    "API login lost the enqueue function": (
        (
            "revoke execute on function procrastinate.aibos_enqueue_v1(text, jsonb) "
            "from {api};"
        ),
        "procrastinate.aibos_enqueue_v1(text, jsonb): ACL is",
    ),
    "worker login may enqueue as itself": (
        (
            "grant execute on function procrastinate.aibos_enqueue_v1(text, jsonb) "
            "to {worker};"
        ),
        (
            "procrastinate.aibos_enqueue_v1(text, jsonb): ACL is",
            "{worker} holds EXECUTE on function aibos_enqueue_v1 [Q]",
        ),
    ),
    "worker login may read a queue table": (
        "grant select on procrastinate.procrastinate_jobs to {worker};",
        "{worker} holds SELECT on table procrastinate_jobs [Q]",
    ),
    "the job role reads the sealed-token table again": (
        "grant select on public.channel_credentials to {job};",
        "public.channel_credentials: {job} holds SELECT [T4]",
    ),
    "sealed-token function executable by the API login": (
        (
            "grant execute on function private.job_channel_token(uuid, uuid, text) "
            "to {api};"
        ),
        "private.job_channel_token(uuid, uuid, text): ACL is",
    ),
    "sealed-token function executable by the worker login": (
        (
            "grant execute on function private.job_channel_token(uuid, uuid, text) "
            "to {worker};"
        ),
        "private.job_channel_token(uuid, uuid, text): ACL is",
    ),
    "sealed-token function executable by PUBLIC": (
        (
            "grant execute on function private.job_channel_token(uuid, uuid, text) "
            "to public;"
        ),
        "private.job_channel_token(uuid, uuid, text): ACL is",
    ),
    "sealed-token function with a search path": (
        (
            "alter function private.job_channel_token(uuid, uuid, text) "
            "set search_path = public;"
        ),
        "private.job_channel_token(uuid, uuid, text): search_path is",
    ),
    "sealed-token function not a definer": (
        "alter function private.job_channel_token(uuid, uuid, text) security invoker;",
        "private.job_channel_token(uuid, uuid, text): the expected SECURITY DEFINER",
    ),
}


# T101: each plant gives exactly one finding and no other (the baseline has none), and
# the one control plants the correct shape and gives none.
MEMBER_SQL = (
    "business_id in (select m.business_id from public.business_members m "
    "where m.user_id = (select auth.uid()))"
)
USER_POLICY = (
    "create policy t101_p on public.{table} for {command} to authenticated "
    "using ({using}){check};"
)
# A policy `to` the job role, over the helper's exact shape, on an append-only table.
JOB_APPEND_ONLY = (
    "create policy t101_j on public.{table} for {command} to {{job}} "
    "using (business_id = (select private.job_business_id()));"
)
SHAPE_PLANTS: dict[str, tuple[str, str | tuple[str, ...]]] = {
    "shape: using (1 = 1)": (
        USER_POLICY.format(table="faqs", command="select", using="1 = 1", check=""),
        "public.faqs: policy t101_p is not the membership shape",
    ),
    "shape: business_id is not null": (
        USER_POLICY.format(
            table="faqs", command="select", using="business_id is not null", check=""
        ),
        "public.faqs: policy t101_p is not the membership shape",
    ),
    "shape: membership or true": (
        USER_POLICY.format(
            table="faqs", command="select", using=f"{MEMBER_SQL} or true", check=""
        ),
        "public.faqs: policy t101_p is not the membership shape",
    ),
    "shape: an update check that is not the membership": (
        USER_POLICY.format(
            table="faqs",
            command="update",
            using=MEMBER_SQL,
            check=" with check (business_id is not null)",
        ),
        "public.faqs: policy t101_p is not the membership shape",
    ),
    "shape: a pinned policy re-created with another body": (
        (
            "drop policy business_members_select on public.business_members; "
            "create policy business_members_select on public.business_members "
            "for select to authenticated using (user_id is not null);"
        ),
        "public.business_members: policy business_members_select is not the membership",
    ),
    # --- review S2: the command, and the set of policies of the pinned tables
    "shape: a pinned select policy re-created for all": (
        (
            "drop policy business_members_select on public.business_members; "
            "create policy business_members_select on public.business_members "
            "for all to authenticated using (user_id = (select auth.uid()));"
        ),
        "public.business_members: policy business_members_select is not the membership",
    ),
    "pinned set: an extra insert policy on audit_events": (
        (
            "create policy t101_p on public.audit_events for insert to authenticated "
            f"with check ({MEMBER_SQL});"
        ),
        "public.audit_events: policy t101_p is not one of the pinned policies",
    ),
    # --- review S1: a unique index that a held id could answer "taken" to
    "unique: an index on id alone on faqs": (
        "create unique index t101_u on public.faqs (id);",
        "public.faqs: unique index t101_u starts with id, not business_id",
    ),
    "unique: an index on an expression on faqs": (
        "create unique index t101_u on public.faqs ((id::text), business_id);",
        "public.faqs: unique index t101_u starts with None, not business_id",
    ),
    "append-only: UPDATE granted on audit_events": (
        "grant update on public.audit_events to authenticated;",
        "public.audit_events: authenticated holds UPDATE, but the table is append-only",
    ),
    "append-only: DELETE granted on llm_calls": (
        "grant delete on public.llm_calls to authenticated;",
        "public.llm_calls: authenticated holds DELETE, but the table is append-only",
    ),
    "append-only: UPDATE granted on snapshots": (
        "grant update on public.snapshots to authenticated;",
        "public.snapshots: authenticated holds UPDATE, but the table is append-only",
    ),
    "append-only: DELETE granted on snapshots": (
        "grant delete on public.snapshots to authenticated;",
        "public.snapshots: authenticated holds DELETE, but the table is append-only",
    ),
    "append-only: an UPDATE policy on snapshots": (
        USER_POLICY.format(
            table="snapshots",
            command="update",
            using=MEMBER_SQL,
            check=f" with check ({MEMBER_SQL})",
        ),
        (
            "public.snapshots: policy t101_p lets rows change, but the table is "
            "append-only"
        ),
    ),
    "append-only: a DELETE policy on audit_events": (
        USER_POLICY.format(
            table="audit_events", command="delete", using=MEMBER_SQL, check=""
        ),
        # An extra user policy on `audit_events` is also outside its pinned set.
        (
            "public.audit_events: policy t101_p lets rows change, but the table",
            "public.audit_events: policy t101_p is not one of the pinned policies",
        ),
    ),
    "append-only: an ALL policy on llm_calls": (
        USER_POLICY.format(
            table="llm_calls",
            command="all",
            using=MEMBER_SQL,
            check=f" with check ({MEMBER_SQL})",
        ),
        (
            "public.llm_calls: policy t101_p lets rows change, but the table is "
            "append-only"
        ),
    ),
    # --- review Q5: T5a also runs for a policy `to` the job role
    "append-only: an UPDATE policy to the job role on snapshots": (
        JOB_APPEND_ONLY.format(table="snapshots", command="update"),
        (
            "public.snapshots: policy t101_j lets rows change, but the table is "
            "append-only"
        ),
    ),
    "append-only: a DELETE policy to the job role on llm_calls": (
        JOB_APPEND_ONLY.format(table="llm_calls", command="delete"),
        (
            "public.llm_calls: policy t101_j lets rows change, but the table is "
            "append-only"
        ),
    ),
    "append-only: an ALL policy to the job role on audit_events": (
        JOB_APPEND_ONLY.format(table="audit_events", command="all"),
        (
            "public.audit_events: policy t101_j lets rows change, but the table is "
            "append-only"
        ),
    ),
}

# The column-level UPDATE grant on an append-only table (review Q5) is found by T4a, and
# also by the rule of the table's own kind (T4 for a table with no column grants, T4r
# for one of `COLUMN_GRANT_TABLES`): two findings each, and no more.
COLUMN_UPDATE_PLANTS: dict[str, tuple[str, tuple[str, str]]] = {
    "snapshots": (
        "grant update (document) on public.snapshots to authenticated;",
        (
            "public.snapshots: authenticated holds UPDATE on column document, but",
            "public.snapshots: column-level grants on document [T4]",
        ),
    ),
    "llm_calls": (
        "grant update (outcome) on public.llm_calls to authenticated;",
        (
            "public.llm_calls: authenticated holds UPDATE on column outcome, but",
            "public.llm_calls: authenticated holds UPDATE on column outcome [T4r]",
        ),
    ),
    "audit_events": (
        "grant update (payload) on public.audit_events to authenticated;",
        (
            "public.audit_events: authenticated holds UPDATE on column payload, but",
            "public.audit_events: authenticated holds UPDATE on column payload [T4r]",
        ),
    ),
}


def assert_exactly(found: list[str], expected: str | tuple[str, ...]) -> None:
    """One finding for each expected text, and no other."""
    wanted = (expected,) if isinstance(expected, str) else expected
    assert len(found) == len(wanted) and all(
        any(text in finding for finding in found) for text in wanted
    ), (wanted, found)


@pytest.mark.parametrize("plant", sorted(SHAPE_PLANTS))
def test_each_shape_and_append_only_plant_gives_exactly_its_own_finding(
    plant: str,
    throwaway_db: str,
    throwaway_principal: JobPrincipal,
    baseline_facts: Facts,
    registry_names: dict[str, frozenset[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CI", raising=False)
    sql, expected = SHAPE_PLANTS[plant]
    sql = sql.replace("{job}", throwaway_principal.role)
    facts = load_facts(
        throwaway_db, sql, throwaway_principal.role, throwaway_principal.names
    )
    found = inventory_from("throwaway", facts).findings(registry_names)
    assert_exactly(found, expected)


@pytest.mark.parametrize("table", sorted(COLUMN_UPDATE_PLANTS))
def test_a_column_level_update_grant_on_an_append_only_table_is_found_by_t4a(
    table: str,
    throwaway_db: str,
    throwaway_principal: JobPrincipal,
    baseline_facts: Facts,
    registry_names: dict[str, frozenset[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CI", raising=False)
    sql, expected = COLUMN_UPDATE_PLANTS[table]
    facts = load_facts(
        throwaway_db, sql, throwaway_principal.role, throwaway_principal.names
    )
    found = inventory_from("throwaway", facts).findings(registry_names)
    assert_exactly(found, expected)


# T318: the rules the migration added each find what they are for: a column a user
# may not write, a grant by column on INSERT, a sealed token another role can read or
# the job role can write.
T318_PLANTS: dict[str, tuple[str, str | tuple[str, ...]]] = {
    "a column of channel_connections a user may not write": (
        (
            "grant update (provider_account_id) on public.channel_connections "
            "to authenticated;"
        ),
        (
            (
                "public.channel_connections: authenticated holds UPDATE on column "
                "provider_account_id [T4r]"
            ),
            (
                "public.channel_connections: authenticated's column-level UPDATE set "
                "drifted"
            ),
        ),
    ),
    "an insert grant by column on channel_connections": (
        "grant insert (id) on public.channel_connections to authenticated;",
        (
            "public.channel_connections: authenticated's column-level INSERT set "
            "drifted: ['id'], expected [] [T4r]"
        ),
    ),
    "the sealed token readable by anon": (
        "grant select on public.channel_credentials to anon;",
        "public.channel_credentials: anon holds SELECT [T4]",
    ),
    "the job role may write a sealed token": (
        "grant insert on public.channel_credentials to {job};",
        "public.channel_credentials: {job} holds INSERT [T4]",
    ),
}


@pytest.mark.parametrize("plant", sorted(T318_PLANTS))
def test_each_t318_rule_finds_its_own_plant(
    plant: str,
    throwaway_db: str,
    throwaway_principal: JobPrincipal,
    baseline_facts: Facts,
    registry_names: dict[str, frozenset[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CI", raising=False)
    sql, expected = T318_PLANTS[plant]
    sql = sql.replace("{job}", throwaway_principal.role)
    facts = load_facts(
        throwaway_db, sql, throwaway_principal.role, throwaway_principal.names
    )
    found = inventory_from("throwaway", facts).findings(registry_names)
    wanted = (expected,) if isinstance(expected, str) else expected
    assert_exactly(
        found, tuple(w.replace("{job}", throwaway_principal.role) for w in wanted)
    )


# Plants that are the allowed shape, so the plants above are found for what they are and
# not because anything extra is. Each gives no finding.
CONTROL_PLANTS: dict[str, str] = {
    "a policy with exactly the membership shape": USER_POLICY.format(
        table="faqs", command="select", using=MEMBER_SQL, check=""
    ),
    # T3b: the server makes the id of these tables, so a unique index on it alone is the
    # allowed exception (the real ones are `audit_events_pkey` and `llm_calls_pkey`)...
    "a unique index on the server-made id of audit_events": (
        "create unique index t101_u on public.audit_events (id);"
    ),
    # ... and a unique index that starts with business_id is the rule.
    "a unique index that starts with business_id": (
        "create unique index t101_u on public.faqs (business_id, question);"
    ),
}


@pytest.mark.parametrize("plant", sorted(CONTROL_PLANTS))
def test_the_allowed_shapes_are_not_a_finding(
    plant: str,
    throwaway_db: str,
    throwaway_principal: JobPrincipal,
    baseline_facts: Facts,
    registry_names: dict[str, frozenset[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CI", raising=False)
    facts = load_facts(
        throwaway_db,
        CONTROL_PLANTS[plant],
        throwaway_principal.role,
        throwaway_principal.names,
    )
    assert inventory_from("throwaway", facts).findings(registry_names) == []


@pytest.fixture(scope="module")
def baseline_facts(throwaway_db: str, throwaway_principal: JobPrincipal) -> Facts:
    return load_facts(
        throwaway_db,
        job_role=throwaway_principal.role,
        names=throwaway_principal.names,
    )


@pytest.mark.parametrize("plant", sorted(PLANTS))
def test_each_planted_violation_is_found(
    plant: str,
    throwaway_db: str,
    throwaway_principal: JobPrincipal,
    baseline_facts: Facts,
    registry_names: dict[str, frozenset[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CI", raising=False)
    owner = f"t009o_{RUN}_{secrets.token_hex(3)}"
    sql, expected = (text.replace("{owner}", owner) for text in PLANTS[plant])
    facts = load_facts(
        throwaway_db, sql, throwaway_principal.role, throwaway_principal.names
    )
    found = inventory_from("throwaway", facts).findings(registry_names)
    assert any(expected in finding for finding in found), (expected, found)


@pytest.mark.parametrize("plant", sorted(JOB_PLANTS))
def test_each_job_plant_gives_exactly_its_own_finding(
    plant: str,
    throwaway_db: str,
    throwaway_principal: JobPrincipal,
    baseline_facts: Facts,
    registry_names: dict[str, frozenset[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T047, criterion 9: each plant, in a rolled-back transaction, gives one finding
    and no other: the baseline has none, so the findings are the plant's own."""
    monkeypatch.delenv("CI", raising=False)
    job, login = throwaway_principal.role, throwaway_principal.login
    names = throwaway_principal.names

    def fill(text: str) -> str:
        return (
            text.replace("{job}", job)
            .replace("{login}", login)
            .replace("{worker}", names.worker)
            .replace("{api}", names.api)
            .replace("{queue}", names.queue)
        )

    sql, wanted = JOB_PLANTS[plant]
    expected = (
        fill(wanted) if isinstance(wanted, str) else tuple(fill(t) for t in wanted)
    )
    facts = load_facts(throwaway_db, fill(sql), job, throwaway_principal.names)
    found = inventory_from("throwaway", facts).findings(registry_names)
    assert_exactly(found, expected)


def test_the_plants_left_nothing_behind(
    throwaway_db: str,
    throwaway_principal: JobPrincipal,
    baseline_facts: Facts,
    registry_names: dict[str, frozenset[str]],
) -> None:
    # The plants are rolled-back transactions: the inventory is what it was before the
    # first one ran (`baseline_facts` is read before any plant of this module), and
    # nothing this run created is left. Vacuous when run alone, exact after the plants.
    after = load_facts(
        throwaway_db,
        job_role=throwaway_principal.role,
        names=throwaway_principal.names,
    )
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


# --- T047: the job rules on doctored facts --------------------------------------


WORKER_MEMBERSHIPS = [("aibos_job", "aibos_worker"), ("aibos_queue", "aibos_worker")]


@pytest.mark.parametrize(
    ("memberships", "count"),
    [
        ([("aibos_job", "aibos_api")], 0),
        ([("aibos_job", "authenticated")], 1),
        ([("aibos_job", "anon")], 1),
        ([("aibos_queue", "aibos_job")], 1),
        ([("authenticated", "aibos_job")], 1),
    ],
)
def test_membership_findings_know_the_job_role(
    memberships: list[tuple[str, str]], count: int
) -> None:
    """Criterion 9, last paragraph: before T043 only `aibos_job` held by `aibos_api` is
    allowed (facts built by hand name no worker, so this is a database before it)."""
    assert len(membership_findings({"memberships": memberships})) == count


@pytest.mark.parametrize(
    ("memberships", "expected"),
    [
        # the design: the worker holds the two, the API login holds authenticated only
        ([*WORKER_MEMBERSHIPS, ("authenticated", "aibos_api")], []),
        # the API login holding either is no longer allowed (the point of T043)
        (
            [*WORKER_MEMBERSHIPS, ("aibos_job", "aibos_api")],
            ["aibos_api is a member of aibos_job: not on the pinned list [S9]"],
        ),
        (
            [*WORKER_MEMBERSHIPS, ("aibos_queue", "aibos_api")],
            ["aibos_api is a member of aibos_queue: not on the pinned list [S9]"],
        ),
        # the worker holding anything else
        (
            [*WORKER_MEMBERSHIPS, ("authenticated", "aibos_worker")],
            ["aibos_worker is a member of authenticated: not on the pinned list [S9]"],
        ),
        # a worker that cannot become one of the two is a broken install
        (
            [("aibos_job", "aibos_worker")],
            ["aibos_worker is not a member of aibos_queue: required [S9]"],
        ),
        (
            [],
            [
                "aibos_worker is not a member of aibos_job: required [S9]",
                "aibos_worker is not a member of aibos_queue: required [S9]",
            ],
        ),
    ],
)
def test_membership_findings_know_the_worker_login_where_t043_is_applied(
    memberships: list[tuple[str, str]], expected: list[str]
) -> None:
    facts = {
        "job": {"role": "aibos_job", "exists": True, "applied": True, "worker": True},
        "memberships": memberships,
    }
    assert membership_findings(facts) == expected


def test_membership_findings_read_stand_ins_under_their_real_names() -> None:
    """Mode B (T043): the four roles carry the run's tag; the findings and the allowed
    list speak of the real names."""
    names = RoleNames("t043a_ab", "t043w_ab", "t043j_ab", "t043q_ab")
    facts = {
        "job": {
            "role": names.job,
            "names": names._asdict(),
            "exists": True,
            "applied": True,
            "worker": True,
        },
        "memberships": [
            (names.job, names.worker),
            (names.queue, names.worker),
            ("authenticated", names.api),
            (names.job, names.api),
        ],
    }
    assert membership_findings(facts) == [
        "aibos_api is a member of aibos_job: not on the pinned list [S9]"
    ]


def test_membership_findings_read_a_throwaway_job_role_under_its_canonical_name() -> (
    None
):
    facts = {
        "job": {"role": "t047j_x", "exists": True, "applied": True},
        "memberships": [("t047j_x", "anon")],
    }
    assert membership_findings(facts) == [
        "anon is a member of aibos_job: not on the pinned list [S9]"
    ]


def doctored_relation(**changes: Any) -> dict[str, Any]:
    relation: dict[str, Any] = {
        "schema": "public",
        "name": "businesses",
        "kind": "r",
        "owner": "postgres",
        "owner_members": [],
        "rls": True,
        "force": True,
        "id_is_uuid_pk": True,
        "acl": [["postgres", "SELECT", False], ["aibos_job", "SELECT", False]],
        "column_acl": [],
        "policies": [],
        "triggers": [],
        "unique_indexes": [{"name": "businesses_pkey", "columns": ["id"]}],
    }
    relation.update(changes)
    return relation


def job_facts(
    applied: bool = True,
    sources: bool = False,
    websites: bool = False,
    uploads: bool = False,
    channels: bool = False,
    worker: bool = False,
) -> dict[str, Any]:
    return {
        "role": "aibos_job",
        "exists": applied,
        "applied": applied,
        "sources": sources,
        "websites": websites,
        "uploads": uploads,
        "channels": channels,
        "worker": worker,
    }


def test_t4_allows_exactly_job_grants_and_requires_them_where_applied() -> None:
    allowed = tenant_findings(doctored_relation(), job_facts())
    assert not [f for f in allowed if "aibos_job" in f], allowed
    plain = doctored_relation(acl=[["postgres", "SELECT", False]])
    found = tenant_findings(plain, job_facts())
    assert any("the job role aibos_job lacks SELECT" in f for f in found)
    # Before T047 (nothing applied) a missing entry is not a finding.
    before = tenant_findings(plain, job_facts(applied=False))
    assert not any("lacks SELECT" in f for f in before)
    more = doctored_relation(
        acl=[["aibos_job", "SELECT", False], ["aibos_job", "UPDATE", False]]
    )
    assert any(
        "public.businesses: aibos_job holds UPDATE [T4]" in f
        for f in tenant_findings(more, job_facts())
    )
    grantable = doctored_relation(acl=[["aibos_job", "SELECT", True]])
    assert any(
        "WITH GRANT OPTION [T4]" in f for f in tenant_findings(grantable, job_facts())
    )


def test_t4r_reads_the_job_roles_column_grants_against_the_literal() -> None:
    """T206: the job role's column privileges are exactly `JOB_COLUMN_GRANTS`."""
    columns = JOB_COLUMN_GRANTS["public.proposals"]
    entries = [
        [column, "aibos_job", privilege, False]
        for privilege, names in columns.items()
        for column in names
    ]

    def found(extra: list[list[Any]], *, sources: bool = True) -> list[str]:
        relation = doctored_relation(name="proposals", column_acl=entries + extra)
        return job_column_findings(relation, job_facts(sources=sources))

    assert found([]) == []
    # A column the job may not have: `status` on INSERT is what keeps a row `proposed`.
    (finding,) = found([["status", "aibos_job", "INSERT", False]])
    assert "INSERT on column(s) status" in finding
    assert "decided_by" in found([["decided_by", "aibos_job", "UPDATE", False]])[0]
    assert "WITH GRANT OPTION" in found([["note", "aibos_job", "INSERT", True]])[0]
    # A listed column that is missing is a finding where T206 is applied only.
    relation = doctored_relation(name="proposals", column_acl=entries[:-1])
    assert any(
        "lacks" in f for f in job_column_findings(relation, job_facts(sources=True))
    )
    assert job_column_findings(relation, job_facts(sources=False)) == []


def test_t4r_requires_t207s_columns_only_where_its_migration_is_applied() -> None:
    """T207: a page insert and the new count columns are listed (so another column is a
    finding everywhere) and required only where `knowledge_sources.address` exists."""
    pages = JOB_COLUMN_GRANTS["public.documents"]["INSERT"]
    entries = [[column, "aibos_job", "INSERT", False] for column in pages]

    def found(extra: list[list[Any]], *, websites: bool = True) -> list[str]:
        relation = doctored_relation(name="documents", column_acl=entries + extra)
        facts = job_facts(sources=True, websites=websites)
        return job_column_findings(relation, facts)

    assert found([]) == []
    # A page's `id` is the server's.
    assert "id" in found([["id", "aibos_job", "INSERT", False]])[0]
    assert (
        "UPDATE on column(s) text" in found([["text", "aibos_job", "UPDATE", False]])[0]
    )
    bare = doctored_relation(name="documents", column_acl=[])
    assert any(
        "lacks INSERT" in f
        for f in job_column_findings(bare, job_facts(sources=True, websites=True))
    )
    assert job_column_findings(bare, job_facts(sources=True, websites=False)) == []


def test_t4r_requires_t378s_columns_only_where_its_migration_is_applied() -> None:
    """T378: a file's page number is listed and required only where the hash is unique
    among live sources only."""
    listed = JOB_COLUMN_GRANTS["public.documents"]["INSERT"]
    entries = [
        [column, "aibos_job", "INSERT", False]
        for column in listed
        if column != "page_number"
    ]
    relation = doctored_relation(name="documents", column_acl=entries)
    without = job_facts(sources=True, websites=True)
    applied = job_facts(sources=True, websites=True, uploads=True)
    assert job_column_findings(relation, without) == []
    assert "page_number" in job_column_findings(relation, applied)[0]


def test_t5_pins_the_narrowed_job_policies_of_proposals_literally() -> None:
    """T206 (review R2, S3): `proposals`' job INSERT and UPDATE policies are the pinned
    ones, and the plain one shape is a finding for them."""
    plain = "(business_id = ( SELECT private.job_business_id() AS job_business_id))"
    insert_cmd, _, insert_check = JOB_NARROWED[
        ("public.proposals", "proposals_insert_job")
    ]
    update_cmd, update_using, update_check = JOB_NARROWED[
        ("public.proposals", "proposals_update_job")
    ]
    assert insert_check is not None and update_check is not None
    assert update_using is not None

    def found(*policies: dict[str, Any]) -> list[str]:
        relation = doctored_relation(
            name="proposals",
            business_id={"type": "uuid", "notnull": True},
            fk_to_businesses=True,
            index_first=True,
            policies=list(policies),
        )
        return [
            f for f in tenant_findings(relation, job_facts(worker=True)) if "[T5]" in f
        ]

    def job_policy(name: str, cmd: str, qual: str | None, check: str | None) -> Any:
        return {
            "name": name,
            "cmd": cmd,
            "roles": ["aibos_job"],
            "qual": qual,
            "check": check,
        }

    good_insert = job_policy("proposals_insert_job", insert_cmd, None, insert_check)
    good_update = job_policy(
        "proposals_update_job", update_cmd, update_using, update_check
    )
    assert found(good_insert, good_update) == []
    # The one shape is not enough for them any more.
    assert found(job_policy("proposals_insert_job", "a", None, plain))
    assert found(job_policy("proposals_update_job", "w", plain, plain))
    # Every dropped or loosened conjunct is a finding.
    assert found(job_policy("proposals_insert_job", "a", None, plain + " AND true"))
    assert found(
        job_policy(
            "proposals_insert_job",
            "a",
            None,
            insert_check.replace("'website'::text", "'interview'::text"),
        )
    )
    # T301 and T043 (Phase 2 security pass, item 3): the job inserts the five kinds a
    # source can name and nothing else. No kind clause at all, the old refusal of
    # `configuration` alone, or a list widened by one kind (`location`, `preferences`,
    # `configuration` or one not yet made) is a finding where T043 is applied; the old
    # refusal is the allowed shape where it is not yet.
    without = insert_check.replace(f"{_KIND_LIMIT}AND ", "")
    assert found(job_policy("proposals_insert_job", "a", None, without))
    assert found(
        job_policy(
            "proposals_insert_job",
            "a",
            None,
            insert_check.replace(_KIND_LIMIT, _KIND_BEFORE_T043),
        )
    )
    for widened in ("location", "preferences", "configuration", "a_new_kind"):
        assert found(
            job_policy(
                "proposals_insert_job",
                "a",
                None,
                insert_check.replace(
                    "'faq'::text]", f"'faq'::text, '{widened}'::text]"
                ),
            )
        ), widened
    before = doctored_relation(
        name="proposals",
        business_id={"type": "uuid", "notnull": True},
        fk_to_businesses=True,
        index_first=True,
        policies=[
            job_policy(
                "proposals_insert_job",
                "a",
                None,
                insert_check.replace(_KIND_LIMIT, _KIND_BEFORE_T043),
            )
        ],
    )
    assert [f for f in tenant_findings(before, job_facts()) if "[T5]" in f] == []
    assert found(
        job_policy("proposals_update_job", "w", plain, update_check)
    )  # no `status = 'proposed'` in using: a decided row could be reached
    assert found(
        job_policy(
            "proposals_update_job",
            "w",
            update_using,
            update_check.replace("superseded", "proposed"),
        )
    )
    # And another table's job policy is still the one shape.
    other = doctored_relation(
        name="faqs",
        business_id={"type": "uuid", "notnull": True},
        fk_to_businesses=True,
        index_first=True,
        policies=[job_policy("faqs_select_job", "r", plain + " AND true", None)],
    )
    assert any("[T5]" in f for f in tenant_findings(other, job_facts()))


def policy(
    roles: list[str], qual: str | None, check: str | None = None
) -> dict[str, Any]:
    return {"name": "p", "roles": roles, "qual": qual, "check": check}


JOB_SHAPE = "(id = ( SELECT private.job_business_id() AS job_business_id))"


@pytest.mark.parametrize(
    ("roles", "qual", "check", "bad"),
    [
        (["aibos_job"], JOB_SHAPE, None, False),
        (["aibos_job"], "true", None, True),
        (["aibos_job"], "(id = ( SELECT auth.uid() AS uid))", None, True),
        (["aibos_job"], JOB_SHAPE.replace("id =", "created_by ="), None, True),
        (["aibos_job"], None, None, True),
        (["aibos_job"], JOB_SHAPE, "true", True),
        (["aibos_job", "authenticated"], JOB_SHAPE, None, True),
        (["public"], JOB_SHAPE, None, True),
        (
            ["authenticated"],
            "(( SELECT private.job_business_id()) IS NULL)",
            None,
            True,
        ),
        (
            ["authenticated"],
            "(current_setting('aibos.job_xact'::text) = 'x')",
            None,
            True,
        ),
    ],
)
def test_t5_checks_the_job_policy_shape_and_keeps_user_policies_off_the_job_settings(
    roles: list[str], qual: str | None, check: str | None, bad: bool
) -> None:
    rel = doctored_relation(policies=[policy(roles, qual, check)])
    found = [f for f in tenant_findings(rel, job_facts()) if "[T5]" in f]
    assert bool(found) is bad, found
