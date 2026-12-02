import { NextResponse, type NextRequest } from "next/server";
import { hasLocale } from "next-intl";
import { callbackFailure, callbackParams } from "../../../../auth/recovery";
import { describeAuthError } from "../../../../auth/supabase-client";
import { createExchangeClient } from "../../../../auth/supabase-server";
import { getPathname } from "../../../../i18n/navigation";
import { routing } from "../../../../i18n/routing";

// Where the link in the password-reset email returns (T029 part A set the `redirect_to`; this is its
// other half). Auth has already checked the token and redirects here with a one-time `code` and the
// `sb_flow_id` of the flow that asked, which names the PKCE verifier cookie that this browser stored
// when it asked. The handler exchanges the pair for a session (recovery session, `amr: recovery`),
// leaves that session as the only one in the jar and sends the person to the new-password page.
//
// `GET` only: a link is opened with GET and nothing else is answered. No `next` is read, so nothing
// from the request but the locale (a known value) decides where the person lands (T028's open
// redirect). Every answer is a 307 to a relative path built here, with `Cache-Control: no-store`:
// not an absolute URL from `request.url`, which for `-H 127.0.0.1` names `localhost` (see `proxy.ts`)
// and would put the cookies on another host; and not cached, because the answer sets a session.
//
// The exchange is called with the flow id and never without one (the library would then fall back
// to the legacy verifier, which belongs to the most recent flow, not necessarily this link's). A link
// opened in another browser has no verifier here, so it fails, which is the point of PKCE. The cookie
// work, the hidden session and the clean-up after success are in `createExchangeClient`. No
// service-role key is used, and a failure logs only the error's name, code and status: never the
// code, the flow id, a cookie, or Auth's `error_description` from the URL (which is not read).
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ locale: string }> },
): Promise<Response> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return new NextResponse(null, { status: 404 });

  const answer = (href: string | { pathname: string; query: Record<string, string> }) =>
    new NextResponse(null, {
      status: 307,
      headers: { location: getPathname({ href, locale }), "cache-control": "private, no-store" },
    });
  const forgot = (error: "link" | "unavailable") =>
    answer({ pathname: "/forgot-password", query: { error } });

  const found = callbackParams(request.nextUrl.searchParams);
  if (!found) return forgot("link");

  const client = await createExchangeClient();
  if (!client) return forgot("unavailable");

  let failure: unknown;
  try {
    ({ error: failure } = await client.supabase.auth.exchangeCodeForSession(found.code, {
      flowId: found.flowId,
    }));
  } catch (error) {
    failure = error;
  }
  if (failure) {
    console.error(`[web] password recovery callback: ${describeAuthError(failure)}`);
    return forgot(callbackFailure(failure));
  }

  client.leaveOnlyTheNewSession();
  return answer("/reset-password");
}
