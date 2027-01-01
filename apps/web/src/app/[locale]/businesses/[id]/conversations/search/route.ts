import { hasLocale } from "next-intl";
import { searchInbox } from "../../../../../../api/conversations";
import { AuthUnavailableError, currentSession, type Session } from "../../../../../../auth/session";
import { parseBusinessId } from "../../../../../../business/id";
import { fail, readBody, sameOrigin } from "../../../../../../chat/relay";
import { FILTERS } from "../../../../../../conversations/constants";
import { parseCursor } from "../../../../../../conversations/params";
import { routing } from "../../../../../../i18n/routing";

// The search box of "שיחות" asks here (T367, `conversations/search.ts`). A POST, so that what is typed reaches no address
// and no access log, and only from this page (the relay's origin check). The customers are searched with the user's own
// session, so the API and Row-Level Security decide what she finds. It never redirects (a script asks), and nothing typed
// or found is logged.

const BODY_TIMEOUT_MS = 10_000;

// `{query, filter, cursor}` and nothing else. The length of the words is the API's to judge (422).
function parseAsked(text: string) {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    return null;
  }
  if (typeof value !== "object" || value === null || Object.keys(value).length !== 3) return null;
  const { query, filter, cursor } = value as Record<string, unknown>;
  const tab = FILTERS.find((known) => known === filter);
  if (typeof query !== "string" || tab === undefined) return null;
  if (cursor !== null && parseCursor(cursor) === null) return null;
  return { query, filter: tab, cursor: cursor as string | null };
}

export async function POST(
  request: Request,
  { params }: { params: Promise<{ locale: string; id: string }> },
): Promise<Response> {
  if (!sameOrigin(request)) return fail(403, "forbidden_origin");
  const { locale, id: rawId } = await params;
  const id = parseBusinessId(rawId);
  if (!hasLocale(routing.locales, locale) || id === null) return fail(404, "not_found");
  const type = request.headers.get("content-type")?.split(";")[0]?.trim().toLowerCase();
  if (type !== "application/json") return fail(415, "unsupported_media_type");
  const body = await readBody(request, BODY_TIMEOUT_MS);
  if ("status" in body) {
    return fail(body.status, body.status === 413 ? "payload_too_large" : "bad_request");
  }
  const asked = parseAsked(body.text);
  if (asked === null) return fail(400, "bad_request");

  let session: Session | null;
  try {
    session = await currentSession();
  } catch (error) {
    if (error instanceof AuthUnavailableError) return fail(503, "auth_unavailable");
    throw error;
  }
  if (session === null) return fail(401, "unauthenticated");

  const found = await searchInbox(session.accessToken, id, asked);
  if (found.status === "unauthenticated") return fail(401, "unauthenticated");
  if (found.status === "not_found") return fail(404, "not_found");
  if (found.status === "invalid") return fail(422, "validation_error");
  if (found.status !== "ok") return fail(503, "api_unreachable");
  return Response.json(
    { rows: found.page.rows, next_cursor: found.page.next_cursor },
    { headers: { "cache-control": "no-store" } },
  );
}
