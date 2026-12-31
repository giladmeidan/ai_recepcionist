import { hasLocale } from "next-intl";
import { getBusiness } from "../../../../../api/businesses";
import { readInbox } from "../../../../../api/conversations";
import { readDiaryMode } from "../../../../../api/diary";
import { countWaiting } from "../../../../../api/proposals";
import { AuthUnavailableError, currentSession, type Session } from "../../../../../auth/session";
import { parseBusinessId } from "../../../../../business/id";
import { canEdit } from "../../../../../business/labels";
import { COUNT_TIMEOUT_MS } from "../../../../../business/load";
import { fail } from "../../../../../chat/relay";
import type { MenuNumbers } from "../../../../../conversations/menu-numbers";
import { routing } from "../../../../../i18n/routing";

// What the sidebar shows beside its pages (T371), asked after a move between them, when the layout does not run: the two
// counts, 0 for who gets no badge, and whether our own diary is on. The user's own session reads it, so the API and Row-Level
// Security decide who may. It never redirects (a script asks), and nothing else is sent on or logged. One that cannot be
// read is null, and the sidebar keeps the last one.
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

  const { accessToken } = session;
  const read = await getBusiness(accessToken, id);
  if (read.status === "unauthenticated") return fail(401, "unauthenticated");
  if (read.status === "not_found") return fail(404, "not_found");
  if (read.status !== "ok") return fail(503, "api_unreachable");

  const decides = canEdit(read.business.role);
  const options = { timeoutMs: COUNT_TIMEOUT_MS };
  const [suggestions, chats, diary] = await Promise.all([
    decides ? countWaiting(accessToken, id, options) : null,
    decides ? readInbox(accessToken, id, { filter: "paused", cursor: null }, options) : null,
    readDiaryMode(accessToken, id, options),
  ]);
  const numbers: MenuNumbers = {
    suggestions: !decides ? 0 : suggestions?.status === "ok" ? suggestions.waiting : null,
    chats: !decides ? 0 : chats?.status === "ok" ? chats.page.totals.waiting : null,
    diary: diary.status === "ok" ? diary.mode === "own" : null,
  };
  return Response.json(numbers, { headers: { "cache-control": "no-store" } });
}
