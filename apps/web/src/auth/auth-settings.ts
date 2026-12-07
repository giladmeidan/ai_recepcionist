import "server-only";
import { headers } from "next/headers";
import { getSupabaseConfig } from "../config/server-env";
import { AUTH_DOWN_HEADER, createTimeoutFetch } from "./auth-timeout";

// Whether Auth offers "Continue with Google" (T215, decision 4). The button follows Auth, not a flag
// of the web's own, so the two cannot disagree: `GET /auth/v1/settings` is public and says
// `external.google: true | false`. It is read on the server, with the usual 3 s deadline on the call,
// and kept briefly so a page view costs no extra call. Off, unreadable (down, slow, not JSON, not
// configured) and "no answer yet" are all `false`: no button. An unreadable answer is kept for less
// time than a good one, so the button comes back soon after Auth does, and a down Auth is not asked
// on every page view. When the proxy found Auth down earlier in the same request, the answer is
// `false` at once: the page does not wait for a call that would fail the same way.
export const SETTINGS_KEEP_MS = 30_000;
export const SETTINGS_KEEP_FAILED_MS = 5_000;

type Kept = { url: string; google: boolean; until: number };
let kept: Kept | undefined;
let reading: { url: string; promise: Promise<boolean> } | undefined;

// For tests: forget what was kept.
export function resetAuthSettings(): void {
  kept = undefined;
  reading = undefined;
}

async function readGoogle(url: string, key: string): Promise<{ google: boolean; ok: boolean }> {
  try {
    const response = await createTimeoutFetch()(`${url}/auth/v1/settings`, {
      headers: { apikey: key },
      cache: "no-store",
    });
    if (!response.ok) {
      console.error(`[web] auth settings: status ${response.status}`);
      return { google: false, ok: false };
    }
    const body: unknown = await response.json();
    const external = (body as { external?: { google?: unknown } } | null)?.external;
    return { google: external?.google === true, ok: true };
  } catch (error) {
    // The error's name only: a message can echo the address.
    console.error(`[web] auth settings: ${error instanceof Error ? error.name : "unknown"}`);
    return { google: false, ok: false };
  }
}

export async function isGoogleEnabled(): Promise<boolean> {
  const config = getSupabaseConfig();
  if (!config) return false;
  if ((await headers()).get(AUTH_DOWN_HEADER) === "1") return false;
  if (kept && kept.url === config.url && kept.until > Date.now()) return kept.google;
  if (reading && reading.url === config.url) return reading.promise;
  const promise = readGoogle(config.url, config.publishableKey).then(({ google, ok }) => {
    kept = {
      url: config.url,
      google,
      until: Date.now() + (ok ? SETTINGS_KEEP_MS : SETTINGS_KEEP_FAILED_MS),
    };
    return google;
  });
  reading = { url: config.url, promise };
  try {
    return await promise;
  } finally {
    if (reading?.promise === promise) reading = undefined;
  }
}
