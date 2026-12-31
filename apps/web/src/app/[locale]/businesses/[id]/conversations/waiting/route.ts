import { hasLocale } from "next-intl";
import { readInbox } from "../../../../../../api/conversations";
import { AuthUnavailableError, currentSession, type Session } from "../../../../../../auth/session";
import { parseBusinessId } from "../../../../../../business/id";
import { fail } from "../../../../../../chat/relay";
import { routing } from "../../../../../../i18n/routing";

// How many customers wait for a person (T360), asked by the sidebar's badge and by the open "שיחות" (`poller.ts`). The
// number and nothing else: the list is read with the user's own session, so the API and Row-Level Security decide who may
// read it. It never redirects (a script asks), and nothing of the list is sent on or logged.
export async function GET(
  _request: Request,
  { params }: { params: Promise<{ locale: string; id: string }> },
): Promise<Response> {
  const { locale, id: rawId } = await params;
  const id = parseBusinessId(rawId);
  if (!hasLocale(routing.locales, locale) || id === null) return fail(404, "not_found");

  let session: Session | null;
  try {
    session = await currentSession();
  } catch (error) {
    if (error instanceof AuthUnavailableError) return fail(503, "auth_unavailable");
    throw error;
  }
  if (session === null) return fail(401, "unauthenticated");

  const list = await readInbox(session.accessToken, id, { filter: "paused", cursor: null });
  if (list.status === "unauthenticated") return fail(401, "unauthenticated");
  if (list.status === "not_found") return fail(404, "not_found");
  if (list.status !== "ok") return fail(503, "api_unreachable");
  return Response.json(
    { waiting: list.page.totals.waiting },
    { headers: { "cache-control": "no-store" } },
  );
}
