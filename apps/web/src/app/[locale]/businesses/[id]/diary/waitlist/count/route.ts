import { hasLocale } from "next-intl";
import { countWaitlist } from "../../../../../../../api/diary-waitlist";
import {
  AuthUnavailableError,
  currentSession,
  type Session,
} from "../../../../../../../auth/session";
import { parseBusinessId } from "../../../../../../../business/id";
import { fail } from "../../../../../../../chat/relay";
import { routing } from "../../../../../../../i18n/routing";

// How many wait for a time and how many fit one (T394), for "סקירה" and the button in "יומן", which ask after they are
// drawn. The user's own session reads it, so the API and Row-Level Security decide who may. It never redirects (a script
// asks), and nothing else is sent on or logged. A list that is off, on Google or paused counts 0 and 0.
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

  const read = await countWaitlist(session.accessToken, id);
  if (read.status === "unauthenticated") return fail(401, "unauthenticated");
  if (read.status === "not_found") return fail(404, "not_found");
  if (read.status !== "ok") return fail(503, "api_unreachable");
  return Response.json(read.count, { headers: { "cache-control": "no-store" } });
}
