import { readFileSync } from "node:fs";
import { parseEnv } from "node:util";

// The one repo-root `.env` is the only config file (there are no per-app ones). The web app holds
// no provider secrets, so only the keys named here are copied out of it. T007 adds the public
// Supabase values.
export const ROOT_ENV_ALLOWLIST: readonly string[] = ["APP_ENV"];

type Env = Record<string, string | undefined>;

type LoadOptions = {
  file: string;
  allowlist?: readonly string[];
  env?: Env;
};

// Copies allowlisted keys from `file` into `env` (default `process.env`) without overriding values
// that are already set. A missing file loads nothing. Returns the keys it set.
export function loadRootEnv({
  file,
  allowlist = ROOT_ENV_ALLOWLIST,
  env = process.env,
}: LoadOptions): string[] {
  let text: string;
  try {
    text = readFileSync(file, "utf8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return [];
    throw error;
  }

  const loaded: string[] = [];
  for (const [key, value] of Object.entries(parseEnv(text))) {
    if (!allowlist.includes(key) || env[key] !== undefined || value === undefined) continue;
    env[key] = value;
    loaded.push(key);
  }
  return loaded;
}
