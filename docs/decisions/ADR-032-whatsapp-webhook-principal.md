# ADR-032: The WhatsApp webhook's principal: one lookup, then the job principal for that business

## Status

Accepted, 11 December 2026 (the owner approved Q1 of the T315 brief the same day: "accept until T043"). Fills in ADR-021
decision 9 ("the exact shape is that task's ADR"). Modelled on ADR-020, which gets a dated note: the job role gains the
write grants of Decision 3 below, the second set after ADR-026 and ADR-027, with the same residual.

T379, 1 January 2027 (ADR-047): decision 6's "the worker is one process, `WORKER_CONCURRENCY = 1`" and the first "Bad"
consequence are answered. Turns have a lane of their own, 8 at once and at most 3 of one business, and a contact's turns
never run together. A turn still never sleeps (it would hold one of the 8 places), and the API login still has no
EXECUTE on the delayed enqueue (`aibos_enqueue_v4` is the job role's alone, like v2).

T043, 18 December 2026 (ADR-044), the owner's "accept until T043" and Decision 5's residual are answered. The webhook's principal keeps its shape (one definer lookup, then `aibos_job` for that business), but the door runs on the worker login: `DatabaseDoor` gets its own engine on `WORKER_DATABASE_URL`, built only where `WHATSAPP_WEBHOOK_ENABLED=1`, and `private.channel_connection_for_webhook` (Decision 7) is executable by `aibos_worker`, no longer by `aibos_api` (ADR-044 D2, D5; owner, 2026-12-18, W1). Under `make start-live` only the listener on port 8011 holds the worker login (and no engine on `DATABASE_URL`: it builds none), and the main API's command line blanks it; under `make start` and in e2e the main API serves the simulator's webhook and therefore holds it on the door's engine, a residual recorded in ADR-044 D2 (the webhook on its own process and login is a pilot entry, W2). Code on a user-serving API connection can no longer become the job role and write the ten WhatsApp tables; the user routes never use the door's engine. Decision text is not edited.

## Context

The webhook has no signed-in user and no business in the request: Meta posts a body that names a `phone_number_id`. After
the signature check, something must find the business, and everything after that must be unable to touch another one.
ADR-017 and ADR-020 already give two principals: the user (`authenticated`, claims) and the job (`aibos_job`, a business
and a marker, per transaction). The service-role key is forbidden for requests (invariant 1). WhatsApp turns also differ
from interview turns: they wait out a quiet gap, run one per conversation and may be long; `core/turns.py` has one bounded
pool that interview turns share (BEFORE_PILOT, Phase 2 security pass, item 2).

## Decision

1. **The lookup.** One function, `private.channel_connection_for_webhook(provider text, account_id text)`: `SECURITY DEFINER`,
   `stable`, `search_path = ''`, every name `pg_catalog`-qualified, no dynamic SQL, owned by the migration role. It returns
   at most one row of exactly `(business_id uuid, connection_id uuid)` for a connection whose `status = 'active'`, else
   nothing; it returns no status, no credential, no name. EXECUTE is revoked from `public` and granted to `aibos_api` only
   (the login: the webhook runs before any business is known, so the lookup cannot be run by `aibos_job`), which needs
   USAGE on schema `private` (the one schema grant the migration makes; the self-check's `private` ACL lists it). The
   self-check pins the function's shape and grant list exactly, like ADR-018's function, and `channel_connections`' one
   unique index that does not start with `business_id` (`provider`, `provider_account_id`: one account, one business). Residual: code on an `aibos_api`
   connection can ask which business owns a provider account ID; it learns a business ID, not data.
2. **The principal after the lookup.** In one transaction, `business_scope(engine, job_role=JOB_ROLE)` for the business the
   lookup returned (ADR-020 decisions 2 and 4: the marker, the role switch, the end-of-attempt check). The webhook stores
   under that principal and enqueues the turn job in the same transaction (enqueue is already granted, ADR-020 decision 7).
   A body that mixes several `phone_number_id`s is split per number; a number with no active connection gets 200 and
   nothing is stored. **No webhook path uses the service role, `authenticated` or a user's claims.**
3. **Grants to `aibos_job` (owner's Q1, 11 December 2026; exactly this list).** INSERT on `channel_messages`, `contacts`,
   `contact_identities`, `conversations`, `conversation_events`, `tool_invocations`, `messages_taken`, `handoffs`,
   `bookings` and `leads`. UPDATE of four columns of `channel_messages` only (column-level: the provider's id of a message she sent, which is
   unknown when its row is written before the send, and the delivery status, its time and its error code), and UPDATE of
   the phone and phone-verified columns of `contacts` only (the owner's follow-up of 11 December: a phone learnt later
   stays on the same contact). SELECT on those
   tables plus `snapshots`, `active_snapshots`, `channel_connections` and `llm_calls` (the daily spend cap sums it). Already
   held from ADR-026, and used, not widened: INSERT on `llm_calls` and on `audit_events` with a NULL actor. No DELETE
   anywhere, no other UPDATE of a contact, none of an identity, no grant to `aibos_api` or `authenticated` beyond the member policies
   below. Each job policy keeps ADR-020 decision 2's one shape (`business_id = (select private.job_business_id())`); a
   user policy never names the helper. The job matrix forces a case per table and per write privilege.
   **What an inbound row holds (T315 step 3).** The webhook runs before any conversation or turn exists, so the customer's
   text (`body`, or a tap's title) and a tap's id (`reply_id`) are columns of the inbound `channel_messages` row, written
   once at insert and never updated; the worker's turn reads them and copies the words into `conversation_events`. An
   outbound row holds no text. Members can read these rows like any chat; no log or audit event carries them.
4. **User-side policies.** Members SELECT every new table; an owner or administrator INSERTs a `channel_connections` row;
   nobody on the user side inserts a message, contact or status. Every table has `business_id`, RLS and isolation rows.
5. **Residual (owner accepted, Q1, until T043).** Code on an `aibos_api` connection can `SET ROLE aibos_job`, name a
   business and write these rows for it (ADR-020 decisions 1 and 6, now with these ten tables in reach). T043, the
   worker's own login, closes it. A new role `aibos_channel` would have the same residual while `aibos_api` can reach it.
6. **WhatsApp turns run in the worker**, as a job `channels.whatsapp_turn` keyed by CONTACT (no conversation exists when
   the webhook stores a message), under the principal of decision 2; not in `core/turns.py`'s pool. The job never
   sleeps: the quiet gap, and a turn that is still running, are the job scheduling ITSELF again, through
   `JobQueuePort.enqueue_once` (a delay on the database's clock, at most one waiting job per business and contact: the
   `queueing_lock`), because the worker is one process, `WORKER_CONCURRENCY = 1`, shared by every business. That call is
   `procrastinate.aibos_enqueue_v2`, a definer function like `aibos_enqueue_v1` with two more arguments; its only EXECUTE
   is to `aibos_job` (it is in the WhatsApp migration), and it is a grant beyond decision 3's list, for the owner's eye.
   The webhook and a turn's claim take one transaction lock per contact (`pg_advisory_xact_lock`), so a message that
   arrives while the claim reads cannot be missed (no lost wakeup). A turn that dies midway (ADR-023's open-turn rule,
   120 s) is closed `interrupted` and does NOT take its messages: the next job answers them. Interview turns are
   unaffected by a WhatsApp burst.
7. **The request path.** A GET handshake compares the verify token in constant time. A POST reads at most 3 MB plus margin
   while reading, checks the HMAC over the raw bytes in constant time before any parse, and stores nothing on a refusal.
   Unknown numbers and unknown shapes answer 200; a database failure answers 5xx so Meta retries, which is safe because
   messages are stored once. Message text is never logged.

## Consequences

Good:

- One narrow definer function and the existing job principal; no new role, no service role, no new pin family.
- A business's webhook can only write that business's rows; a wrong lookup result is the only way across, and it returns
  one business ID.

Bad:

- The worker is one process for every business. A WhatsApp turn holds it for as long as the model call takes (at most
  its 90 s deadline), so one slow turn delays another business's job (the interview's extraction, a document read). The
  waits are not held (decision 6); the calls are. Raising `WORKER_CONCURRENCY`, or a worker of its own for this job, is
  the way out and is for T318 or the pilot (BEFORE_PILOT).
- The job role can now write ten more tables (decision 5): until T043, a bug in code on an API connection can write chats,
  contacts and bookings for any business. It is a recorded residual, not a fix.
- A job-written `bookings` row has no user behind it; the tool's audit event carries a NULL actor (ADR-026).
- A lookup on a public path is one more query per webhook; it is a single indexed read.

## Alternatives considered

- **A role `aibos_channel`.** Same residual, a new cluster-wide role, pins and membership tests.
- **The service-role key in the webhook.** Forbidden by invariant 1.
- **`aibos_job` runs the lookup.** The business is unknown before it; it would need a cross-business read policy.

## Revisit when

T043 lands (drop the membership); the first call that reads a contact's phone or token through the lookup; or a webhook
needs to write for several businesses in one transaction.

## Note, 2026-12-17 (T318: INSERT narrowed; the webhook-only listener)

Decision 4 said an owner or administrator INSERTs a `channel_connections` row, but only the service checked the role; T318's
migration puts the role in the policy (`INSERT` with an owner-or-administrator check), and UPDATE is by column grant (the card's
columns and `status`) with the same role check. Decisions 1 to 3 are untouched: the lookup function and the job role's grants
do not change.

Decision 7's public edge gains a second way in, for the owner's own run only. `make start-live` runs a second process, the same
application wrapped by `core/webhook_only.py`, on its own port; a Cloudflare quick tunnel (`make whatsapp-tunnel`, no account)
points at that port and nowhere else. The wrapper forwards a GET or a POST on exactly `/v1/webhooks/whatsapp` and answers 404
to every other path and method and to any websocket, before the application sees the request, so no sign-in, owner or health
route is reachable from the internet. The signature and the verify token are still the whole defence of the webhook itself. The
address is random each run and lives only while the owner runs the tunnel; no rate limit stands in front (BEFORE_PILOT N4
stays: Cloudflare's quick tunnels cap 200 requests in flight). Live mode refuses to start with the simulator or the fake Graph
on, a missing value, or the committed test values for the app secret or verify token.

The listener itself refuses to start (whatever `APP_ENV` says) with the webhook off, an empty app secret or verify token, or either
committed test value, and `make start-live` blanks the credentials key, the model key and Google's client secret on its command
line: the one process the internet reaches holds none of what opens a sealed token. Decision 1's unique index of a provider's
account id now holds among `active` connections only (T318's migration): a number its owner disconnected can be connected by
another business (Meta's proof is still needed), while the lookup, which already answered `active` rows only, still finds at most
one business for an account id.
