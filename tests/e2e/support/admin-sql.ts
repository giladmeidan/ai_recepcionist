import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";
import { test } from "@playwright/test";

// THE ADMIN PATH, as in tests/integration/conftest.py `run_admin_sql`: one `psql -U postgres`
// inside the local db container. No credential, no service-role key; it works only where the local
// stack runs. Used for cleanup and for counting rows, never to make the app do something.
function container(): string {
  const config = readFileSync(path.resolve(__dirname, "../../../supabase/config.jsonc"), "utf8");
  const project = /"project_id"\s*:\s*"([^"]+)"/.exec(config);
  if (project === null) throw new Error("no project_id in supabase/config.jsonc");
  return `supabase_db_${project[1]}`;
}

export function runAdminSql(sql: string, database = "postgres"): string[] {
  const out = execFileSync(
    "docker",
    ["exec", "-i", container(), "psql", "-U", "postgres", "-d", database].concat([
      "-X",
      "-q",
      "-At",
      "-v",
      "ON_ERROR_STOP=1",
    ]),
    { input: sql, encoding: "utf8", timeout: 30_000 },
  );
  return out.split("\n").filter((line) => line !== "");
}

// SQL is built only from this run's tag, which `runTag()` makes from hex digits.
export const E2E_PREFIX = "e2e-";

export function runTag(): string {
  const tag = process.env.E2E_RUN;
  if (tag === undefined || !/^[0-9a-f]{8}$/.test(tag)) throw new Error("E2E_RUN is not set");
  return tag;
}

// The address of the test user `name` in one round of `--repeat-each` (T341): a test gets its own round; outside a
// test (the teardown) the round is passed. Round 0, the only one of a plain run, is `name` alone; a later round adds
// `zz` and its number in letters (0 is a, 1 is b), so the shape stays the one the cleanup and the guards accept. A
// name holding `zz` is refused, so no name can be read as another name's round.
export function emailOf(name: string, round: number = test.info().repeatEachIndex): string {
  if (!/^[a-z]+$/.test(name) || name.includes("zz"))
    throw new Error("test user names are lowercase letters without zz");
  const letters = String(round).replace(/\d/g, (digit) => "abcdefghij"[Number(digit)]!);
  return `${E2E_PREFIX}${name}${round === 0 ? "" : `zz${letters}`}-${runTag()}@example.com`;
}

// The exact shape `emailOf` makes. The cleanup matches this and nothing wider, so a hand-made
// `e2e-...@gmail.com` account in the local stack is never touched.
const RUN_EMAIL = "'^e2e-[a-z]+-[0-9a-f]{8}@example[.]com$'";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

// The database the API keeps businesses in: the stack's own, unless `E2E_BUSINESS_DATABASE` names another (a local
// run of an unmerged migration on a throwaway database, `docs/process/testing.md`).
function businessDatabase(): string {
  const database = process.env.E2E_BUSINESS_DATABASE ?? "postgres";
  if (!/^[a-z0-9_]+$/.test(database)) throw new Error("not a database name");
  return database;
}

// SQL on the database the API keeps businesses in (`businessDatabase`): a spec's own edit of a business it made. The
// same database as `runAdminSql` on CI; on a throwaway database (`throwaway_run.py`) it is that one.
export function runBusinessSql(sql: string): string[] {
  return runAdminSql(sql, businessDatabase());
}

export type Cleaned = { businesses: number; users: number; left: number };

// Deletes the businesses first: `businesses.created_by` has no foreign key, so deleting a user
// would leave its business behind (business_members, audit_events and llm_calls cascade). The
// count of businesses still owned by these users is taken BEFORE the users go, when the link
// still exists, and the count of users after. `left` is the sum of the two and must be 0.
function deleteWhere(userFilter: string): Cleaned {
  const rows = runAdminSql(`
    with gone as (
      delete from public.businesses
        where created_by in (select id from auth.users where ${userFilter}) returning 1
    ) select count(*) from gone;
    select count(*) from public.businesses
      where created_by in (select id from auth.users where ${userFilter});
    with gone as (delete from auth.users where ${userFilter} returning 1) select count(*) from gone;
    select count(*) from auth.users where ${userFilter};
  `).map(Number);
  const [businesses = NaN, businessesLeft = NaN, users = NaN, usersLeft = NaN] = rows;
  return { businesses, users, left: businessesLeft + usersLeft };
}

// Users and businesses of earlier runs that were killed before they cleaned up.
export function sweepStale(): void {
  deleteWhere(`email ~ ${RUN_EMAIL} and created_at < now() - interval '1 hour'`);
}

// Deletes this run's users and businesses. SQL is built from the tag, so the tag is checked here,
// whatever the caller did.
export function cleanRun(tag: string): Cleaned {
  if (!/^[0-9a-f]{8}$/.test(tag)) throw new Error("not a run tag");
  return deleteWhere(`email ~ ${RUN_EMAIL} and email like '%-${tag}@example.com'`);
}

// Businesses created by (or joined by) one test user: the create-error spec's "the stub took the
// call" check.
export function businessCountOf(email: string): number {
  if (!/^e2e-[a-z]+-[0-9a-f]{8}@example\.com$/.test(email)) throw new Error("not a test email");
  const [userId] = runAdminSql(`select id from auth.users where email = '${email}'`);
  if (userId === undefined || !UUID.test(userId)) return 0;
  const rows = runAdminSql(
    `select (select count(*) from public.businesses where created_by = '${userId}')
          + (select count(*) from public.business_members where user_id = '${userId}')`,
    businessDatabase(),
  );
  return Number(rows[0]);
}

// Makes a source look as if nothing had moved it for 20 minutes: queued, no one reading it (the list says "stalled",
// which the API computes after 15). Only for a source of a business a test made, on the business database.
export function stallSource(businessId: string, name: string): void {
  if (!UUID.test(businessId)) throw new Error("not a business id");
  if (!/^[A-Za-z0-9._-]{1,100}$/.test(name)) throw new Error("not a plain file name");
  runAdminSql(
    `update public.knowledge_sources set status = 'queued', failure_code = null, started_at = null,
       finished_at = null, suggested_count = 0, known_count = 0, dropped_count = 0, over_cap_count = 0,
       rejected_before_count = 0, updated_at = now() - interval '20 minutes'
     where business_id = '${businessId}' and name = '${name}'`,
    businessDatabase(),
  );
}

// A member of a business that a test made, with the role the screen under test needs (there is no route that
// invites one yet). The user's id is read where Auth keeps users (the stack's own database); the row goes to the
// database the API uses (`businessDatabase`). Both ids are checked here, because SQL is built from them.
export function addMember(
  businessId: string,
  email: string,
  role: "administrator" | "operator" | "viewer",
): void {
  if (!UUID.test(businessId)) throw new Error("not a business id");
  if (!/^e2e-[a-z]+-[0-9a-f]{8}@example\.com$/.test(email)) throw new Error("not a test email");
  const [userId] = runAdminSql(`select id from auth.users where email = '${email}'`);
  if (userId === undefined || !UUID.test(userId)) throw new Error("no such test user");
  runAdminSql(
    `insert into public.business_members (business_id, user_id, role) values ('${businessId}', '${userId}', '${role}')`,
    businessDatabase(),
  );
}

// `count` businesses created by one test user, as if she had made them (T051's cap counts `created_by`, so no member
// row is needed): a spec of the account's limit would otherwise make ten through the form. Their names say what they
// are. The user's id is read where Auth keeps users; the rows go to the database the API uses.
export function giveBusinesses(email: string, count: number): void {
  if (!/^e2e-[a-z]+-[0-9a-f]{8}@example\.com$/.test(email)) throw new Error("not a test email");
  if (!Number.isInteger(count) || count < 1 || count > 50) throw new Error("not a small count");
  const [userId] = runAdminSql(`select id from auth.users where email = '${email}'`);
  if (userId === undefined || !UUID.test(userId)) throw new Error("no such test user");
  runAdminSql(
    `insert into public.businesses (id, name, time_zone, category, created_by)
     select gen_random_uuid(), 'Limit ' || n, 'Asia/Jerusalem', 'other', '${userId}'
     from generate_series(1, ${count}) as n`,
    businessDatabase(),
  );
}

// The owner's side of a setup interview, as if they had answered `texts` (there is no route to write one without a
// model turn): each message, answered. Only for a business a test made, on the business database.
export function addInterview(businessId: string, texts: string[]): void {
  if (!UUID.test(businessId)) throw new Error("not a business id");
  const rows = texts.map((body, n) => {
    const quoted = body.replaceAll("'", "''");
    return `insert into public.onboarding_messages (business_id, seq, turn, kind, message_key, body)
        values ('${businessId}', ${2 * n + 1}, ${n + 1}, 'owner_message', gen_random_uuid(), '${quoted}');
      insert into public.onboarding_messages (business_id, seq, turn, kind, body, fallback)
        values ('${businessId}', ${2 * n + 2}, ${n + 1}, 'reply', null, 'empty');`;
  });
  runAdminSql(
    `insert into public.onboarding_sessions (business_id) values ('${businessId}') on conflict do nothing;
     ${rows.join("\n")}`,
    businessDatabase(),
  );
}

// What the Brain's preferences row says about where it came from, and when a change was made (for a test to tell the
// owner's save from an approved suggestion). Empty when there is no row.
export function preferencesSource(businessId: string): string {
  if (!UUID.test(businessId)) throw new Error("not a business id");
  return (
    runAdminSql(
      `select source from public.preferences where business_id = '${businessId}'`,
      businessDatabase(),
    )[0] ?? ""
  );
}

// The newest reply row of a setup interview: the panel code kept (JSON, or "-") and the code that says what code refused of the
// model's panel (or "-"). For a test of what was stored, never to make the app do something.
export function lastReplyPanel(businessId: string): { panel: unknown; dropped: string } {
  if (!UUID.test(businessId)) throw new Error("not a business id");
  const [row] = runAdminSql(
    `select coalesce(panel::text, 'null') || '|' || coalesce(panel_dropped, '-')
       from public.onboarding_messages
      where business_id = '${businessId}' and kind = 'reply' order by seq desc limit 1`,
    businessDatabase(),
  );
  if (row === undefined) throw new Error("no reply row");
  const cut = row.lastIndexOf("|");
  return { panel: JSON.parse(row.slice(0, cut)), dropped: row.slice(cut + 1) };
}

// A business's Google Calendar as a finished connect leaves it, without the stored credentials: enough for what the Brain
// says is behind booking (T366), not for a booking. Only for a business a test made.
export function connectCalendar(businessId: string): void {
  if (!UUID.test(businessId)) throw new Error("not a business id");
  runAdminSql(
    `insert into public.integrations (business_id, provider, scopes, capabilities, connected_by)
     select id, 'google_calendar', array['calendar'], array['check_availability', 'create_booking'], created_by
     from public.businesses where id = '${businessId}'`,
    businessDatabase(),
  );
}

// Makes a business's Google Calendar need a reconnect, as a check that met `invalid_grant` leaves it (T303): the e2e
// API's fake Google is in its own process, where a test cannot script it. Only for a business a test made.
export function calendarNeedsReconnect(businessId: string): void {
  if (!UUID.test(businessId)) throw new Error("not a business id");
  runAdminSql(
    `update public.integrations set status = 'needs_reconnect', last_checked_at = now(),
       last_check_code = 'invalid_grant', updated_at = now()
     where business_id = '${businessId}' and provider = 'google_calendar'`,
    businessDatabase(),
  );
}

// Makes a business's own WhatsApp number need a reconnect, as a check that found Meta refusing the token leaves it
// (T318): the e2e API's fake Graph answers by the token typed, and the stored one is good. The simulator's connection
// is left alone. Only for a business a test made.
export function whatsappNeedsReconnect(businessId: string): void {
  if (!UUID.test(businessId)) throw new Error("not a business id");
  runAdminSql(
    `update public.channel_connections set last_checked_at = now(), last_check_code = 'token_refused'
     where business_id = '${businessId}' and channel = 'whatsapp' and not simulated`,
    businessDatabase(),
  );
}

// A business's trial on the placeholder plan (T452), as `make demo` leaves one: the API's writer is the job role and
// no route starts one, so a spec that needs the screen's subscription part writes the same two rows as the stack's
// owner. The trial ends at the business's own midnight, as `start_trial` writes it: the period close and the preview
// refuse a trial that ends at any other hour (T455), so the screen would show its "could not be calculated" card.
// Only for a business a test made.
export function startTrial(businessId: string, cycle: "monthly" | "yearly" = "monthly"): void {
  if (!UUID.test(businessId)) throw new Error("not a business id");
  runAdminSql(
    `with s as (
       insert into public.billing_subscriptions
         (business_id, status, cycle, anchor_date, catalog_version, trial_ends_at)
       values ('${businessId}', 'trialing', '${cycle}', current_date - 3, 1,
               (current_date + 11)::timestamp at time zone
                 (select time_zone from public.businesses where id = '${businessId}'))
       returning id)
     insert into public.billing_subscription_items
       (business_id, subscription_id, price_id, quantity, active_from)
     select '${businessId}', id, 'plan.placeholder.${cycle}.ils.v1', 1, current_date - 3 from s`,
    businessDatabase(),
  );
}

// A closed first period of that trial's subscription (T455), as the period close writes it: one statement and its one
// base line (net 100.00, VAT 17.00). The close itself is the integration tests'; the screen only reads the rows. Only for
// a business a test made, after `startTrial`.
export function closeFirstPeriod(businessId: string): void {
  if (!UUID.test(businessId)) throw new Error("not a business id");
  runAdminSql(
    `with st as (
       insert into public.billing_statements
         (business_id, subscription_id, period_number, period_first_day, period_end_day, period_days,
          period_start, period_end, catalog_version, currency, net_minor, vat_minor, gross_minor,
          vat_basis_points, carry_forward_minor, usage, fingerprint)
       select '${businessId}', id, 0, anchor_date, anchor_date + 30, 30,
              anchor_date::timestamp at time zone 'UTC', (anchor_date + 30)::timestamp at time zone 'UTC',
              1, 'ILS', 10000, 1700, 11700, 1700, 0, '{}'::jsonb, repeat('a', 64)
       from public.billing_subscriptions where business_id = '${businessId}'
       returning id)
     insert into public.billing_statement_lines
       (business_id, statement_id, position, kind, price_id, quantity, amount_minor, currency)
     select '${businessId}', id, 1, 'base', 'plan.placeholder.monthly.ils.v1', 1, 10000, 'ILS' from st`,
    businessDatabase(),
  );
}

// A business's WhatsApp number as `make whatsapp-sim` connects one (T315, `ensure_simulated_connection`): an active
// connection whose account id is `sim.<business id>`, the id the signed test webhook of `whatsapp_customer.py` names.
// No route connects a number yet (that is the owner's own step with Meta), so a spec that needs a chat writes the one
// row. Only for a business a test made.
export function connectWhatsapp(businessId: string): string {
  if (!UUID.test(businessId)) throw new Error("not a business id");
  const account = `sim.${businessId}`;
  runAdminSql(
    `insert into public.channel_connections (business_id, channel, provider, provider_account_id)
     values ('${businessId}', 'whatsapp', 'whatsapp_cloud', '${account}')`,
    businessDatabase(),
  );
  return account;
}

// Which calendar a business books in (T354), for a spec about something else: the app's own way is the switch, which
// asks for a team first and decides about every appointment ahead. Only for a business a test made.
export function setDiaryMode(businessId: string, mode: "google" | "own"): void {
  if (!UUID.test(businessId)) throw new Error("not a business id");
  runAdminSql(
    `insert into public.diary_settings (business_id, mode) values ('${businessId}', '${mode}')
     on conflict (business_id) do update set mode = excluded.mode`,
    businessDatabase(),
  );
}
