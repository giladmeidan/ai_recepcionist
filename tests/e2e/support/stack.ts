import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

// Which local stack this checkout uses (T391), as `scripts/stacks.py` reads it: the AIBOS_STACK line that
// `make up STACK=second` wrote into the root .env, and that stack's row in scripts/stacks.txt. No line: main.
const root = path.resolve(__dirname, "../../..");

function stack(): { name: string; project: string; offset: number } {
  const env = path.join(root, ".env");
  const text = existsSync(env) ? readFileSync(env, "utf8") : "";
  const name = [...text.matchAll(/^AIBOS_STACK=([^\r\n]+)/gm)].at(-1)?.[1] ?? "main";
  const row = readFileSync(path.join(root, "scripts/stacks.txt"), "utf8")
    .split("\n")
    .map((line) => line.split(" "))
    .find((cells) => cells[0] === name);
  if (row === undefined) throw new Error(`no stack called ${name} in scripts/stacks.txt`);
  return { name, project: row[1]!, offset: Number(row[2]) };
}

function config(): string {
  return readFileSync(path.join(root, "supabase/config.jsonc"), "utf8");
}

/** The database container of this checkout's stack. */
export function dbContainer(): string {
  const { name, project } = stack();
  const main = /"project_id"\s*:\s*"([^"]+)"/.exec(config())?.[1];
  if (main === undefined) throw new Error("no project_id in supabase/config.jsonc");
  return `supabase_db_${name === "main" ? main : project}`;
}

/** The host port of a section of supabase/config.jsonc on this checkout's stack. */
export function stackPort(section: "api" | "local_smtp"): number {
  const found = new RegExp(`"${section}"\\s*:\\s*\\{[^}]*?"port"\\s*:\\s*(\\d+)`).exec(config());
  if (found === null) throw new Error(`no ${section}.port in supabase/config.jsonc`);
  return Number(found[1]) + stack().offset;
}

/** The file server of `make up` (`scripts/storage.sh`). */
export function storagePort(): string {
  return String(54328 + stack().offset);
}
