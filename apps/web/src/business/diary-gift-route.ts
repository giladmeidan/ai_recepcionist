import "server-only";
import { hasLocale } from "next-intl";
import { suggestGiftTerms, type PressFailure } from "../api/diary-gift";
import { AuthUnavailableError, currentSession, type Session } from "../auth/session";
import { fail, sameOrigin } from "../chat/relay";
import { routing } from "../i18n/routing";
import { parseBusinessId } from "./id";

// The AI's suggestion (T373), for a page that cannot hold the API token. A route handler and not a server action: Next
// runs actions one at a time, so a save pressed while the model works would wait behind it. The checks are the chat
// relay's: the origin, the address, the session read on the server; there is no body. Nothing of the answer is logged.
export type SuggestParams = { locale: string; id: string };

const STATUS: Partial<Record<PressFailure["status"], number>> = {
  unauthenticated: 401,
  forbidden: 403,
  not_found: 404,
  diary_off: 409,
  too_many: 429,
  unavailable: 503,
};

export async function suggestGiftRoute(
  request: Request,
  { locale, id }: SuggestParams,
): Promise<Response> {
  if (!sameOrigin(request)) {
    console.error("[web] gift suggestion refused: origin");
    return fail(403, "forbidden");
  }
  const businessId = parseBusinessId(id);
  if (!hasLocale(routing.locales, locale) || businessId === null) return fail(404, "not_found");

  let session: Session | null;
  try {
    session = await currentSession();
  } catch (error) {
    if (error instanceof AuthUnavailableError) return fail(503, "unavailable");
    throw error;
  }
  if (session === null) return fail(401, "unauthenticated");

  const result = await suggestGiftTerms(session.accessToken, businessId, locale);
  if (result.status === "ok") {
    return Response.json(
      { suggestion: result.suggestion },
      { headers: { "cache-control": "no-store" } },
    );
  }
  const status = STATUS[result.status];
  return status === undefined ? fail(502, "error") : fail(status, result.status);
}
