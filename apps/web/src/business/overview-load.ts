import "server-only";
import type { BusinessView } from "../api/businesses";
import type { InboxRow } from "../api/conversations";
import { readAppointments } from "../api/diary";
import { readBusinessOverview, type Overview } from "../api/overview";
import { readPublishView, type PublishView } from "../api/snapshots";
import { readBrain, readLiveVersion } from "../api/brain";
import { readWhatsapp } from "../api/whatsapp";
import type { AppLocale } from "../i18n/locale";
import { loadSession } from "../setup/load";
import { addDays, localDay, startOfDay } from "./diary-time";
import { canEdit } from "./labels";
import { bookingOf, type GoLive } from "./go-live";
import {
  loadBrain,
  loadDiaryMode,
  loadDiaryUse,
  loadWaitingCount,
  loadWaitingInbox,
  optionalValue,
} from "./load";
import { calendarState, todayList, whatsappState, type TodayList } from "./overview";
import { nothingWaits } from "./publish-state";

// What "סקירה" is drawn from (T366). In every field a null is a read that did not come, and its card says so; none of
// these reads can fail the page. What is left until she answers customers (`GoLive`) is part of it: `published` is the
// live version, false when nothing was ever published.
export type DashboardData = GoLive & {
  // The server's clock at this draw: today's date and "how long ago".
  now: Date;
  // The first of the waiting customers, newest first, and how many there are.
  waiting: { rows: InboxRow[]; total: number } | null;
  // These two are for an owner or an administrator; not read for anyone else.
  suggestions: number | null;
  unpublished: { version: number } | false | null;
  // The salon keeps a waiting list (T394). How many fit a free time is not read here: the browser asks it once the page is
  // drawn. True also when the diary's state could not be read: then the question's own answer decides.
  waitlist: boolean;
  today: TodayList | null;
  overview: Overview | null;
};

// How long each of the page's own reads may take: longer than the sidebar's counts, these are the page itself. They run
// together, except our diary's appointments, which wait for the diary mode first, and a reader's publish view, which waits
// for the live version. The Brain is not bounded by this: it
// is the frame's read too (`loadBrain`, for the city in the sidebar), which the layout waits for as long as the API's
// client does.
const TIMEOUT_MS = 5000;

const liveOf = (view: PublishView): Exclude<GoLive["published"], null> =>
  view.live != null && { version: view.live.version };

export async function loadDashboard(
  locale: AppLocale,
  business: BusinessView,
  now: Date = new Date(),
): Promise<DashboardData> {
  const { id, time_zone: zone } = business;
  const decides = canEdit(business.role);
  const today = localDay(now, zone);

  const value = <R extends { status: string }, T>(
    read: (accessToken: string, options: { timeoutMs: number }) => Promise<R>,
    pick: (ok: Extract<R, { status: "ok" }>) => T,
  ) => optionalValue(locale, id, TIMEOUT_MS, read, pick);

  const mode = loadDiaryMode(locale, id);
  const appointments = mode.then((own) =>
    own !== "own"
      ? null
      : value(
          (token, options) =>
            readAppointments(
              token,
              id,
              startOfDay(today, zone),
              startOfDay(addDays(today, 2), zone),
              options,
            ),
          (ok) => ({ entries: ok.entries, gift: ok.gift ?? null }),
        ),
  );

  const live = value(
    (token, options) => readLiveVersion(token, id, options),
    (ok) => ok.live ?? (false as const),
  );
  // The publish conditions, for everyone until the first publish (or while that is not known: the view says it too); after it only what waits to be published is asked, by
  // who decides on it.
  const readsPublish = decides
    ? Promise.resolve(true)
    : live.then((one) => one === null || one === false);
  const publishView = readsPublish.then((asks) =>
    asks
      ? value(
          (token, options) => readPublishView(token, id, options),
          (ok) => ok.view,
        )
      : null,
  );

  const [liveVersion, session, whatsapp, brain, inbox, suggestions, publish, overview, diary] =
    await Promise.all([
      live,
      loadSession(locale, id),
      value(
        (token, options) => readWhatsapp(token, id, options),
        (ok) => whatsappState(ok.view),
      ),
      loadBrain(locale, id),
      loadWaitingInbox(locale, id),
      decides ? loadWaitingCount(locale, id) : null,
      publishView,
      value(
        (token, options) => readBusinessOverview(token, id, options),
        (ok) => ok.overview,
      ),
      appointments,
    ]);
  const booksIn = await mode;
  const use = await loadDiaryUse(locale, id);
  // Two reads say what is live: one that fails does not hide the checklist, nor the version.
  const published = liveVersion ?? (publish === null ? null : liveOf(publish));

  return {
    now,
    published,
    setup: session?.state ?? null,
    gates: publish?.gates ?? null,
    whatsapp,
    booking: brain.status === "ok" ? bookingOf(brain.brain) : null,
    calendar: calendarState(booksIn, brain.status === "ok" ? brain.brain.calendar : null),
    waiting: inbox === null ? null : { rows: inbox.rows, total: inbox.totals.waiting },
    suggestions,
    // Before the first publish there is nothing to be behind of; the status says it is not published.
    unpublished:
      publish === null
        ? null
        : publish.live != null && !nothingWaits(publish) && { version: publish.live.version },
    waitlist: use === null || (use.mode === "own" && !use.paused && use.waitlist),
    today: todayList(booksIn, overview, diary?.entries ?? null, today, zone, diary?.gift),
    overview,
  };
}

// The same for the setup's last chapter (T365), asked from the browser whenever the chapter is drawn: `setup` is known
// there, the rest is read again.
export async function loadGoLive(
  locale: AppLocale,
  id: string,
  setup: GoLive["setup"],
): Promise<GoLive> {
  const [mode, whatsapp, brain, view] = await Promise.all([
    loadDiaryMode(locale, id),
    optionalValue(
      locale,
      id,
      TIMEOUT_MS,
      (token, options) => readWhatsapp(token, id, options),
      (ok) => whatsappState(ok.view),
    ),
    optionalValue(
      locale,
      id,
      TIMEOUT_MS,
      (token, options) => readBrain(token, id, options),
      (ok) => ok.brain,
    ),
    optionalValue(
      locale,
      id,
      TIMEOUT_MS,
      (token, options) => readPublishView(token, id, options),
      (ok) => ok.view,
    ),
  ]);
  return {
    published: view === null ? null : liveOf(view),
    setup,
    gates: view?.gates ?? null,
    whatsapp,
    calendar: calendarState(mode, brain?.calendar ?? null),
    booking: brain === null ? null : bookingOf(brain),
  };
}
