import "server-only";

// The server-side settings the web app reads, always at request time (never at build time, so the
// build needs no `.env`). Only the keys in `ROOT_ENV_ALLOWLIST` ever reach `process.env` from the
// root `.env`. A missing or invalid value is logged once, by variable name only: never the value.
type Env = Record<string, string | undefined>;

export type SupabaseConfig = { url: string; publishableKey: string };

// The documented local API port (apps/api). Used when `API_BASE_URL` is unset, so a `.env` made
// before T028 still works.
export const DEFAULT_API_BASE_URL = "http://127.0.0.1:8010";

// Next bundles the proxy and the pages separately, so each has its own copy of this module. The set
// lives on `globalThis` so a variable is still reported once per server process, not once per bundle.
const store = globalThis as { __aibosEnvReported?: Set<string> };
const reported = (store.__aibosEnvReported ??= new Set<string>());

function report(name: string, problem: string): void {
  if (reported.has(name)) return;
  reported.add(name);
  console.error(`[web] ${name} is ${problem}; features that need it are unavailable.`);
}

// For tests: forget which variables were already reported.
export function resetServerEnvLog(): void {
  reported.clear();
}

// A bare http or https origin: no path (a lone `/` is fine), query, fragment or credentials.
function parseOrigin(value: string): string | null {
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  const bare =
    (url.protocol === "http:" || url.protocol === "https:") &&
    url.pathname === "/" &&
    url.search === "" &&
    url.hash === "" &&
    url.username === "" &&
    url.password === "";
  return bare ? url.origin : null;
}

function readOrigin(name: string, value: string | undefined): string | null | undefined {
  if (value === undefined || value.trim() === "") return undefined;
  const origin = parseOrigin(value.trim());
  if (origin === null) report(name, "not a bare http or https origin");
  return origin;
}

// Null when Supabase is not configured: callers treat that as "Auth unavailable".
export function getSupabaseConfig(env: Env = process.env): SupabaseConfig | null {
  const url = readOrigin("SUPABASE_URL", env.SUPABASE_URL);
  if (url === undefined) report("SUPABASE_URL", "missing");
  const publishableKey = env.SUPABASE_PUBLISHABLE_KEY?.trim();
  if (!publishableKey) report("SUPABASE_PUBLISHABLE_KEY", "missing");
  return url && publishableKey ? { url, publishableKey } : null;
}

// Null when `API_BASE_URL` is set to something that is not an origin.
export function getApiBaseUrl(env: Env = process.env): string | null {
  const url = readOrigin("API_BASE_URL", env.API_BASE_URL);
  return url === undefined ? DEFAULT_API_BASE_URL : url;
}

// The local setup, said so (`APP_ENV=local`): the only place the switch to our own diary is drawn (T348). Unset or
// anything else is not local. The API makes the same check before it switches.
export function isLocalSetup(env: Env = process.env): boolean {
  return env.APP_ENV?.trim() === "local";
}
