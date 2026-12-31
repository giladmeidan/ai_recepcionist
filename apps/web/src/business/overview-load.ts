import "server-only";
import type { BusinessView } from "../api/businesses";
import type { InboxRow } from "../api/conversations";
import { readAppointments } from "../api/diary";
import { readBusinessOverview, type Overview } from "../api/overview";
import { readPublishView } from "../api/snapshots";
import { readLiveVersion } from "../api/brain";
import { readWhatsapp } from "../api/whatsapp";
import type { Session } from "../auth/session";
import type { AppLocale } from "../i18n/locale";
import { loadSession } from "../setup/load";
import type { OnboardingState } from "../setup/view";
import { addDays, localDay, startOfDay } from "./diary-time";
import { canEdit } from "./labels";
import { loadBrain, loadDiaryMode, loadWaitingCount, loadWaitingInbox, optional } from "./load";
import {
  calendarState,
  todayList,
  whatsappState,
  type CalendarState,
  type TodayList,
  type WhatsappState,
} from "./overview";
import { nothingWaits } from "./publish-state";

// What "סקירה" is drawn from (T366). In every field a null is a read that did not come, and its card says so; none of
// these reads can fail the page.
export type DashboardData = {
  // The server's clock at this draw: today's date and "how long ago".
  now: Date;
  // The live version; false: nothing was ever published.
  published: { version: number } | false | null;
  setup: OnboardingState | null;
  whatsapp: WhatsappState | null;
  calendar: CalendarState | null;
  // The first of the waiting customers, newest first, and how many there are.
  waiting: { rows: InboxRow[]; total: number } | null;
  // These two are for an owner or an administrator; not read for anyone else.
  suggestions: number | null;
  unpublished: { version: number } | false | null;
  today: TodayList | null;
  overview: Overview | null;
};

// How long each of the page's own reads may take: longer than the sidebar's counts, these are the page itself. They run
// together, except our diary's appointments, which wait for the diary mode first. The Brain is not bounded by this: it
// is the frame's read too (`loadBrain`, for the city in the sidebar), which the layout waits for as long as the API's
// client does.
const TIMEOUT_MS = 5000;

export async function loadDashboard(
  locale: AppLocale,
  business: BusinessView,
  now: Date = new Date(),
): Promise<DashboardData> {
  const { id, time_zone: zone } = business;
  const decides = canEdit(business.role);
  const today = localDay(now, zone);

  // One optional read of the API: its value, or null.
  const value = <R extends { status: string }, T>(
    read: (session: Session, options: { timeoutMs: number }) => Promise<R>,
    pick: (ok: Extract<R, { status: "ok" }>) => T,
  ) =>
    optional<T>(locale, id, async (session) => {
      const result = await read(session, { timeoutMs: TIMEOUT_MS });
      return result.status === "ok" ? pick(result as Extract<R, { status: "ok" }>) : null;
    });

  const mode = loadDiaryMode(locale, id);
  const appointments = mode.then((own) =>
    own !== "own"
      ? null
      : value(
          (s, options) =>
            readAppointments(
              s.accessToken,
              id,
              startOfDay(today, zone),
              startOfDay(addDays(today, 2), zone),
              options,
            ),
          (ok) => ok.entries,
        ),
  );

  const [published, session, whatsapp, brain, inbox, suggestions, publish, overview, diary] =
    await Promise.all([
      value(
        (s, options) => readLiveVersion(s.accessToken, id, options),
        (ok) => ok.live ?? (false as const),
      ),
      loadSession(locale, id),
      value(
        (s, options) => readWhatsapp(s.accessToken, id, options),
        (ok) => whatsappState(ok.view),
      ),
      loadBrain(locale, id),
      loadWaitingInbox(locale, id),
      decides ? loadWaitingCount(locale, id) : null,
      decides
        ? value(
            (s, options) => readPublishView(s.accessToken, id, options),
            (ok) => ok.view,
          )
        : null,
      value(
        (s, options) => readBusinessOverview(s.accessToken, id, options),
        (ok) => ok.overview,
      ),
      appointments,
    ]);
  const booksIn = await mode;

  return {
    now,
    published,
    setup: session?.state ?? null,
    whatsapp,
    calendar: calendarState(booksIn, brain.status === "ok" ? brain.brain.calendar : null),
    waiting: inbox === null ? null : { rows: inbox.rows, total: inbox.totals.waiting },
    suggestions,
    // Before the first publish there is nothing to be behind of; the status says it is not published.
    unpublished:
      publish === null
        ? null
        : publish.live != null && !nothingWaits(publish) && { version: publish.live.version },
    today: todayList(booksIn, overview, diary, today, zone),
    overview,
  };
}
