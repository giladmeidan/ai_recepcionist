import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";

// THE ADMIN PATH, as in tests/integration/conftest.py `run_admin_sql`: one `psql -U postgres`
// inside the local db container. No credential, no service-role key; it works only where the local
// stack runs. Used for cleanup and for counting rows, never to make the app do something.
function container(): string {
  const config = readFileSync(path.resolve(__dirname, "../../../supabase/config.jsonc"), "utf8");
  const project = /"project_id"\s*:\s*"([^"]+)"/.exec(config);
  if (project === null) throw new Error("no project_id in supabase/config.jsonc");
  return `supabase_db_${project[1]}`;
}

export function runAdminSql(sql: string): string[] {
  const out = execFileSync(
    "docker",
    ["exec", "-i", container(), "psql", "-U", "postgres", "-d", "postgres"].concat([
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

export function emailOf(name: string): string {
  if (!/^[a-z]+$/.test(name)) throw new Error("test user names are lowercase letters");
  return `${E2E_PREFIX}${name}-${runTag()}@example.com`;
}

// Deletes the businesses first: `businesses.created_by` has no foreign key, so deleting a user
// would leave its business behind. business_members, audit_events and llm_calls cascade.
function deleteWhere(userFilter: string): void {
  runAdminSql(`
    delete from public.businesses where created_by in (select id from auth.users where ${userFilter});
    delete from auth.users where ${userFilter};
  `);
}

// Users and businesses of one run, and of runs that were killed before they cleaned up.
export function sweepStale(): void {
  deleteWhere(`email like '${E2E_PREFIX}%' and created_at < now() - interval '1 hour'`);
}

export function cleanRun(tag: string): number {
  deleteWhere(`email like '${E2E_PREFIX}%-${tag}@example.com'`);
  const left = runAdminSql(`
    select (select count(*) from auth.users where email like '${E2E_PREFIX}%-${tag}@example.com')
         + (select count(*) from public.businesses where name like '%${tag}%');
  `);
  return Number(left[0]);
}

// Businesses created by (or members of) one test user, for the "nothing was created" check.
export function businessCountOf(email: string): number {
  if (!/^e2e-[a-z]+-[0-9a-f]{8}@example\.com$/.test(email)) throw new Error("not a test email");
  const rows = runAdminSql(`
    select (select count(*) from public.businesses
              where created_by in (select id from auth.users where email = '${email}'))
         + (select count(*) from public.business_members
              where user_id in (select id from auth.users where email = '${email}'));
  `);
  return Number(rows[0]);
}
