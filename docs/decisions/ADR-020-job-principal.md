# ADR-020: The job principal

## Status

Accepted, 1 December 2026 (owner decisions Q1 to Q6, same day; Q6 narrowed after review, same day: "Accept narrower Q6", Decision 6). Confirms ADR-017 Decision 8 for jobs; amends ADR-018 Decisions 2, 4 and 5 by dated Status notes there (no Decision text is edited).

T206, 6 December 2026 (ADR-026): the first write grants to `aibos_job`, with the owner's yes (2026-12-06, residual accepted until T043): Decision 3 (no audit events) now allows an audit INSERT whose actor is NULL, and Decision 6's residual has real reach (the job role may write `proposals`, `llm_calls`, `audit_events` and part of `knowledge_sources` for the business it names). The grants are column-level where they must be, and every job policy keeps Decision 2's one shape except the two on `proposals` (INSERT and UPDATE), which carry what the owner approved in their own clauses: a `file` or `website` source, `proposed`, no person; and only an open such row, only to `superseded` (orchestrator, after review, 2026-12-06; `JOB_NARROWED` in the self-check).

T207, 7 December 2026 (ADR-027): a second set of write grants to `aibos_job`, with the owner's yes (2026-12-07, residual accepted until T043): INSERT of the pages of a website into `documents` (named columns, one policy of Decision 2's shape) and UPDATE of `pages`, `characters`, `pages_without_text`, `pages_not_read` and `suggested_kinds` on `knowledge_sources`. Decision 6's residual grows by exactly this; still no UPDATE or DELETE of a document.

T315, 11 December 2026 (ADR-032): a third set of write grants to `aibos_job`, with the owner's yes (2026-12-11, residual accepted until T043): INSERT on ten tables of the WhatsApp channel (messages, contacts, identities, conversations and their events, tool invocations, messages taken, handoffs, bookings, leads) UPDATE of four columns of `channel_messages` (the provider's id of a sent message and the delivery status) and of the phone columns of `contacts`, so a public webhook and a worker turn can run as the job principal for the business one narrow lookup names. Decision 6's residual grows by exactly this list.

T043, 18 December 2026 (ADR-044), the residual "accepted until T043" (Decisions 1 and 6, and the T206, T207 and T315 notes above) is answered. Decision 1: `aibos_job`'s members are exactly `aibos_worker` and the migration role; `aibos_api` is no longer a member, so code serving a signed-in owner cannot `SET ROLE aibos_job` (nor `set_config('role', ...)`; 42501, a test on an API connection). Decision 6, **accepted again by the owner on 2026-12-18**: out-of-process isolation removes the API login from the set that can switch; it does not close tamper-and-restore, which needs no role switch. The residual that stays is the worker login's trust boundary: code on it (handlers, the webhook door) can name another business mid-transaction, and the end-of-attempt check still catches a state left changed. `test_tamper_and_restore_commits_the_recorded_residual` stays and runs on the worker login. The job role's write grants (the T206, T207, T315, T303, T306, T452 to T458, T323, T301, T309, T318 and T321 sets) keep working under the new login and are unchanged, except `proposals_insert_job`, now limited to the five kinds a source can name, and `channel_credentials`, where the job role's table SELECT is gone (ADR-044 D7). Nothing in Decisions 1 to 8 is edited.

## Context

Product plan 9.4: "Workers run each job under its `business_id` tenant context." Until now a job carried its business but ran as the worker's login, which holds nothing on any tenant table, so every tenant read failed closed (ADR-017 Decision 3, T033). The first job that reads tenant data (T207, the website crawl) needs a principal. Facts: `SET ROLE` checks the session user, so any code on an `aibos_api` connection can switch to a role granted to `aibos_api`; any role can set the custom settings the job's business rides in; `SET ROLE NONE` is open to every user; the unmerged role must never reach the shared database (`workflow.md`).

## Decision

1. **The role.** `aibos_job`: `NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT`, owns nothing, member of nothing; granted to `aibos_api` with `SET true, INHERIT false, ADMIN false`; its members are exactly `aibos_api` and the migration role (the migration refuses any other). The file is pinned by name and SHA-256 (`CLUSTER_WIDE_PINS`, `PINNED_ROLES`). `aibos_api` now has three memberships: `authenticated`, `aibos_queue`, `aibos_job`. **Residual (owner accepted, Q2):** code on an `aibos_api` connection, the API included, can `SET ROLE aibos_job`, set a business and its marker, and read what the role may read for that business. Same class as ADR-017's and ADR-018 Decision 3's; closed by a worker login of its own (T043).
2. **The helper and the policy shape.** `private.job_business_id()`: `SECURITY INVOKER`, `stable`, `search_path = ''`, every name `pg_catalog`-qualified, EXECUTE for `aibos_job` only. It returns `nullif(current_setting('aibos.job_business_id', true), '')::uuid` only when `aibos.job_xact` equals `pg_current_xact_id_if_assigned()::text` (the top-level id, savepoints included, never assigned by the call), else NULL; a non-UUID value raises 22P02. A job policy is `to aibos_job` only and exactly `<key> = (select private.job_business_id())` (`id` on the root, `business_id` elsewhere); a user policy (`to authenticated`) never names the helper or an `aibos.job_` setting, because any role can set those. Self-check rules T4, T5, F2, F3, S4, Q and S9 pin all of it, with plants.
3. **Grants (owner decisions Q3, Q4).** A job may SELECT its own `businesses` row and nothing else: nothing on `business_members` or `audit_events`, no INSERT, UPDATE or DELETE anywhere (`JOB_GRANTS` in the self-check; the job matrix forces a case for every table, and for any write privilege the granted-branch case). Jobs write no audit events yet: the first job that must record one decides the actor model. Each later tenant table grants the job role what its jobs need, in its own migration.
4. **The scope switches per transaction.** `business_scope(engine, job_role=...)` runs the role check, `apply_job_business` (which never switches role: an API enqueue transaction runs it as `aibos_api`), then `set_config('role', :role, true)`, then the handler. The switch is transaction-local, so the next transaction on the pooled connection runs as the login. `open_business_scope` always passes `JOB_ROLE`; the worker threads `job_role` like `queue_role`. ~~`job_role=None` is the scope as T033 built it (no principal); only tests reach it, so that T049's queue tests run unchanged. A follow-up row, after T049, moves them to principal mode and deletes it.~~ *Amended 2026-12-01 (T076):* the `None` mode is deleted. `job_role` is a required keyword argument with no default, so every scope switches to its role and runs the end-of-attempt check (6); no handler transaction runs as the login. The queue tests run as a throwaway job role.
5. **The wrapper session and the transaction guard (T048).** The session a handler receives raises `HandlerSessionMisuse` on `commit`, `rollback`, `close` and `reset` before any SQL (in both modes until T076 removed the `None` mode, 2026-12-01); the scope lifts that to end the transaction. Savepoints work. Review found the session API itself offers other ways to end the transaction (`execute(text("commit"))`, `get_transaction().commit()`, the connection's commit), so the scope also marks the DBAPI connection while a handler runs and an engine-level guard refuses (a) a statement that starts with `COMMIT`, `END`, `ABORT`, `ROLLBACK` (but not `ROLLBACK TO SAVEPOINT`) or `PREPARE TRANSACTION`, also after a `;`, and (b) any commit or rollback of the connection (the SQLAlchemy `commit` and `rollback` events). As the backstop for a route they miss, the scope reads `pg_current_xact_id()` at the start and again at the end and fails the attempt if it moved (the committed work stays committed). Role statements are not text-matched: the end check (6) is their mechanism, a text match cannot see `set_config('role', ...)` or a `DO` block, and the specified error for a role change is `JobPrincipalChanged`. This guards against mistakes, not against a handler that is determined to reach around it.
6. **The end-of-attempt check (Q6, narrowed by the owner on 2026-12-01).** After the handler returns, the scope checks that `current_user` is still the job role and that the business and the marker are still its own; otherwise it raises `JobPrincipalChanged` (permanent, no value in the message) and the attempt rolls back. **What it catches:** a handler that LEAVES its role, business or marker changed (buggy code). **What it does not catch:** a handler that changes them, acts, and puts them back. The check reads the final state only, so the writes made while switched commit with the job (an enqueue for another business today; any write the job role is granted later), and the reads made while switched are unseen. In-process SQL cannot be fenced. This is a recorded residual of the same class as ADR-018 Decision 5 and ADR-017's (code on an `aibos_api` connection can already do it), widened by the principal. It is pinned by a test (`test_tamper_and_restore_commits_the_recorded_residual`), so it cannot silently change. Owner decision (2026-12-01): accept it as stated, until the worker has a login of its own (T043).
7. **Enqueue from a job (Q5).** `aibos_job` holds USAGE on schema `procrastinate` and EXECUTE on `aibos_enqueue_v1(text, jsonb)`, and nothing else there; the function's marker check ties an enqueue to the job's own business, as for `aibos_api`. These two grants are in the principal migration, not in a `*_procrastinate_*` file (the seam would name the absent real role). `authenticated` still fails closed.
8. **Throwaway names, modes A and B.** The throwaway-database fixture applies the pinned role file only where its role exists (mode A); otherwise it leaves it out, prints one line, and makes `t047j_<hex>` and `t047l_<hex>` instead, applying later files with the one word `aibos_job` replaced, and drops both. Under `CI` or `REQUIRE_JOB_ROLE` mode B is refused before `create database`. Mode A runs in CI and after the window, so a name-dependent bug cannot hide.
9. **The prefix refusal (T045).** `aibos_enqueue_v1` also refuses a task name starting with `procrastinate.`, written `procrastinat[e]\.` so the seam's `switch_names` leaves it intact.

## Consequences

Good:

- A job reads only its own business, proved for every tenant table now and later; the login still holds nothing.
- One helper, one policy shape, one self-check rule for it.
- The unmerged role never touches the shared cluster.

Bad:

- Two residuals (Decisions 1 and 6), recorded, not fixed. `aibos_api` has a third membership, so older checkouts fail their exact-membership tests after the window.
- ~~A `None` mode lives in `business_scope` until the follow-up.~~ Gone since T076 (2026-12-01): `job_role` is required.
- Mode B differs from production by one word.
- Notes from review, not fixed: the role migration refuses extra members of `aibos_job` but not roles `aibos_job` is a member of (a pre-existing `aibos_job` holding, say, `service_role` with SET would pass it; the API's startup check follows SET chains and S9 flags the pair, so it is caught elsewhere); the fixture picks mode A on the role's existence alone, so a role that exists without its membership would be given the membership by a test build (the migration makes both in one transaction, so it cannot arise). A run killed in mode B leaves its two `t047` roles; no code removes roles it did not make (docs/process/testing.md says how a person does).

## Alternatives considered

- **The marker expression inline in each policy.** One security-critical expression copied into every later table; the self-check could only pattern-match it.
- **A role per business, or `BYPASSRLS` with `WHERE business_id`.** Rejected by ADR-003/017: the database, not the query, enforces isolation.
- **Default the scope to `aibos_job`.** Needs ~30 edited lines in T049's file; rejected for this task.

## Revisit when

Before the first write grant to the job role (a write committed while switched is the Decision 6 residual with real reach), or at T043, when the worker gets its own login (drop the `aibos_job` membership of `aibos_api`; out-of-process isolation closes the residual), or when the first job that must audit (T207, T210) needs more than SELECT on `businesses`.

## Note, 2026-12-16 (T455: a lookup across businesses)

The billing tick (ADR-040) is the one loop that does not run inside a business: it calls `private.billing_due_businesses`
on the worker's login, which returns business ids only and is executable by `aibos_api` alone. It reads and writes nothing
else; every close then runs as one business's job principal under this ADR's scope. The job role gains SELECT on
`usage_events` and the three statement tables, column-level INSERT on the statement and adjustment tables, and UPDATE of
`billing_subscriptions.next_close_at` (the owner's go, T455). The residual of decision 6 applies to them until T043.

## Note, 2026-12-16 (T457: the card and the charges)

The collection (ADR-041) is the second loop that crosses businesses: `private.billing_collect_due` returns ids only and is
executable by `aibos_api` alone, like the close's. Every collection then runs as one business's job principal. The job role
gains SELECT on `billing_accounts`, `billing_payment_methods` and `billing_charges`, column-level INSERT and narrow UPDATE
on the two new tables, and UPDATE of `billing_subscriptions.next_collect_at` (the owner's go, T457). The handler uses the
job's side transactions only, so the attempt's own transaction holds nothing during a provider call. The residual of
decision 6 applies to all of it until T043.
