"use server";

import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { getSupabaseConfig } from "../config/server-env";
import { isGoogleEnabled } from "./auth-settings";
import { localeOf } from "./form-input";
import {
  googleRedirectUrl,
  isAuthorizeUrl,
  originIsThisHost,
  type GoogleStartState,
} from "./google";
import { safeNextPath } from "./next-path";
import { requestOrigin } from "./recovery";
import { describeAuthError } from "./supabase-client";
import { authKnownDown, createOAuthStartClient } from "./supabase-server";

// Starts "Continue with Google" (T215, ADR-028). The button is a form post, so a forged post is
// possible and this checks everything the page's rules check:
// - the page's own origin comes from `Origin`, and it must name the host the request came to
//   (`originIsThisHost`); a missing, odd or foreign one gets the notice and no call;
// - Auth must say Google is on (`isGoogleEnabled`). With Google off the library would still build an
//   `/authorize` address, and the browser would land on Auth's raw JSON error;
// - `next` is checked (`safeNextPath`) and rides on the callback's own address; the callback checks
//   it again;
// - the browser is sent only to Auth's `/authorize` on the configured Supabase origin.
// The PKCE verifier cookie is written by the library (`createOAuthStartClient`: no session cookie is
// seen or touched). `prompt=select_account` makes Google always ask which account, so a shared
// browser never signs in the wrong one silently. Default scopes, so no sensitive scope, and no
// Google token is kept. Nothing is logged but the error's name, code and status.
export async function startGoogleAction(
  _previous: GoogleStartState,
  formData: FormData,
): Promise<GoogleStartState> {
  const unavailable: GoogleStartState = { error: "googleUnavailable" };
  const requestHeaders = await headers();
  const origin = requestOrigin(requestHeaders.get("origin"));
  const config = getSupabaseConfig();
  if (!origin || !originIsThisHost(origin, requestHeaders)) return unavailable;
  if (!config || (await authKnownDown())) return unavailable;
  if (!(await isGoogleEnabled())) return unavailable;

  const client = await createOAuthStartClient();
  if (!client) return unavailable;

  const locale = localeOf(formData);
  const next = safeNextPath(formData.get("next"));
  let target: string | undefined;
  try {
    const { data, error } = await client.auth.signInWithOAuth({
      provider: "google",
      options: {
        redirectTo: googleRedirectUrl(origin, locale, next),
        queryParams: { prompt: "select_account" },
      },
    });
    if (error) console.error(`[web] google start: ${describeAuthError(error)}`);
    target = data?.url ?? undefined;
  } catch (error) {
    console.error(`[web] google start: ${describeAuthError(error)}`);
  }
  if (!isAuthorizeUrl(target, config.url)) return unavailable;

  // Outside the try: `redirect` works by throwing.
  return redirect(target as string);
}
