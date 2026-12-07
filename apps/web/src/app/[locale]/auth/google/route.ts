import { NextResponse, type NextRequest } from "next/server";
import { hasLocale } from "next-intl";
import { callbackNext } from "../../../../auth/google";
import { callbackFailure, callbackParams } from "../../../../auth/recovery";
import { describeAuthError } from "../../../../auth/supabase-client";
import { createExchangeClient } from "../../../../auth/supabase-server";
import { getPathname } from "../../../../i18n/navigation";
import { routing } from "../../../../i18n/routing";

// Where Google's round trip returns (T215, ADR-028), the other half of `startGoogleAction`. Google
// sent the person to Auth, Auth has checked everything with Google and redirects here with a
// one-time `code` and the `sb_flow_id` of the flow that started (it names the PKCE verifier cookie
// this browser stored when it started). The handler exchanges the pair for a session, leaves that as
// the only session in the jar, and sends the person to the checked `next`. It is built like the
// recovery callback (T092 D1 to D5), on the same helpers, and the same reasons apply:
// - `GET` only; `HEAD` is exported to answer 405, or Next would run `GET` for a link preview and
//   spend the one-time code;
// - every answer is a 307 to a relative path built here (never an absolute URL from `request.url`),
//   `Cache-Control: private, no-store`, and a `Location` that ends in `#`: Auth's own redirect may
//   carry a fragment (`#error=...`), and an empty one makes the browser drop it;
// - the exchange is always called with the flow id, through the client that hides the session cookie
//   and cleans up after a success (`createExchangeClient`). A failure touches no session cookie;
// - a flow lasts 300 s from the press, and a callback opened in another browser has no verifier:
//   both fail, which is the point of PKCE.
// Auth's failure redirect (`?error=access_denied&...`, put before our own query) has no `code`, so it
// is the same as a missing one: the notice "google". Its `error_description` is never read, shown or
// logged. A refused or unusable exchange is "google", an Auth that is down, slow or limited is
// "unavailable". `next` is read from this request's own query and checked again; it only ever picks
// a local path. No service-role key is used, and a failure logs only the error's name, code and
// status.
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ locale: string }> },
): Promise<Response> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return new NextResponse(null, { status: 404 });

  const answer = (href: string | { pathname: string; query: Record<string, string> }) =>
    new NextResponse(null, {
      status: 307,
      headers: {
        location: `${getPathname({ href, locale })}#`,
        "cache-control": "private, no-store",
      },
    });
  const signIn = (error: "google" | "unavailable") =>
    answer({ pathname: "/sign-in", query: { error } });

  const found = callbackParams(request.nextUrl.searchParams);
  if (!found) return signIn("google");

  const client = await createExchangeClient();
  if (!client) return signIn("unavailable");

  let failure: unknown;
  let signedIn = false;
  try {
    const { data, error } = await client.supabase.auth.exchangeCodeForSession(found.code, {
      flowId: found.flowId,
    });
    failure = error;
    signedIn = data?.session != null;
  } catch (error) {
    failure = error;
  }
  if (!failure && !signedIn) {
    // Auth said yes and sent no session: not a case that should happen.
    console.error("[web] google callback returned no session");
    return signIn("unavailable");
  }
  if (failure) {
    console.error(`[web] google callback: ${describeAuthError(failure)}`);
    return signIn(callbackFailure(failure) === "link" ? "google" : "unavailable");
  }

  client.leaveOnlyTheNewSession();
  return answer(callbackNext(request.nextUrl.searchParams));
}

// A HEAD is not a visit: Next would otherwise answer it by running `GET`.
export async function HEAD(): Promise<Response> {
  return new NextResponse(null, {
    status: 405,
    headers: { allow: "GET", "cache-control": "private, no-store" },
  });
}
