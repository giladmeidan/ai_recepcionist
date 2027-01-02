import "server-only";
import { cache } from "react";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { readBrain, readLiveVersion } from "../api/brain";
import { getBusiness } from "../api/businesses";
import { readPreferenceDefaults } from "../api/preferences";
import { readPublishView } from "../api/snapshots";
import {
  readAppointments,
  readBookingTemplates,
  readDiaryMode,
  readDiarySettings,
  readDiaryStaff,
  readTimeOff,
} from "../api/diary";
import { readDraftStatus } from "../api/diary-draft";
import { readGiftRule, readGiftTerms } from "../api/diary-gift";
import { readWaitlist } from "../api/diary-waitlist";
import {
  readBilling,
  readBillingAccount,
  readBillingCard,
  readBillingPreview,
  readBillingStatements,
  readCardSetupState,
} from "../api/billing";
import { countWaitingChats, readInbox } from "../api/conversations";
import { readIntegrations } from "../api/integrations";
import { readWhatsapp } from "../api/whatsapp";
import { countWaiting, readProposals, type Proposals } from "../api/proposals";
import { readOverview } from "../api/simulation";
import { readSources, type SourceView } from "../api/sources";
import { prefillAddress } from "../sources/view";
import { AuthUnavailableError, redirectToSignIn, requireUser, type Session } from "../auth/session";
import type { AppLocale } from "../i18n/locale";
import { routing } from "../i18n/routing";
import { parseBusinessId } from "./id";

type ReadResult =
  { status: "ok" } | { status: "unauthenticated" } | { status: "not_found" } | { status: "error" };

// The session check, then one read of one business. It ends the request itself where the answer is not
// something to show:
//  - no session, or the API refuses the token: a redirect to sign-in, whose `next` is built from the
//    validated id, never from the request path;
//  - the API says 404 (another user's business and an id that does not exist look the same): the
//    not-found page, which the layout can send as a real 404 because no loading boundary is above it.
// Auth or the API being down is a result, not a throw: the caller shows its error state.
async function load<R extends ReadResult>(
  locale: AppLocale,
  id: string,
  read: (accessToken: string, id: string) => Promise<R>,
): Promise<Extract<R, { status: "ok" }> | { status: "error" }> {
  const path = `/businesses/${id}`;
  let accessToken: string;
  try {
    ({ accessToken } = await requireUser(locale, path));
  } catch (error) {
    // Auth is down: say so. A redirect here would look like a sign-out.
    if (error instanceof AuthUnavailableError) return { status: "error" };
    throw error;
  }

  const result = await read(accessToken, id);
  if (result.status === "unauthenticated") return redirectToSignIn(locale, path);
  if (result.status === "not_found") notFound();
  if (result.status === "error") return { status: "error" };
  return result as Extract<R, { status: "ok" }>;
}

// The reads of the pages under `/businesses/<id>`. The segment's layout and its pages ask for the same
// ones, and React `cache` makes each one API call per request (outside a server render, in the unit
// tests, it does not cache).
export const loadBusiness = cache((locale: AppLocale, id: string) => load(locale, id, getBusiness));
export const loadBrain = cache((locale: AppLocale, id: string) => load(locale, id, readBrain));
// The publish screen's view (T307): the draft's hash, the gates, what changes and the history. An error is the
// page's error state: publishing from a view that could not be read is not offered.
export const loadPublishView = cache((locale: AppLocale, id: string) =>
  load(locale, id, readPublishView),
);
// The connections' card (T303): whether connecting works here and the Google Calendar connection.
export const loadIntegrations = cache((locale: AppLocale, id: string) =>
  load(locale, id, readIntegrations),
);
// The billing screen (T452): the subscription and its period. The details are read apart (`loadBillingAccount`), and
// only for a member who may edit them.
// The WhatsApp card (T318), its own read: a failure is the card's own error, never the page's.
export const loadWhatsapp = cache((locale: AppLocale, id: string) =>
  load(locale, id, readWhatsapp),
);
export const loadBilling = cache((locale: AppLocale, id: string) => load(locale, id, readBilling));
export const loadBillingAccount = cache((locale: AppLocale, id: string) =>
  load(locale, id, readBillingAccount),
);
// The owner's and an administrator's money (T455): the preview of this period and the closed statements.
export const loadBillingPreview = cache((locale: AppLocale, id: string) =>
  load(locale, id, readBillingPreview),
);
export const loadBillingStatements = cache((locale: AppLocale, id: string) =>
  load(locale, id, readBillingStatements),
);
// The card on file (T457), its own read: a failure is the card's own error, never the page's.
export const loadBillingCard = cache((locale: AppLocale, id: string) =>
  load(locale, id, readBillingCard),
);
// Where one card setup stands (T460), after the owner came back from the card page.
export const loadCardSetupState = cache((locale: AppLocale, id: string, attemptId: string) =>
  load(locale, id, (token, business) => readCardSetupState(token, business, attemptId)),
);
export const loadLiveVersion = cache((locale: AppLocale, id: string) =>
  load(locale, id, readLiveVersion),
);

// The booking settings and the templates they start from (T350). The list names no business; it is read with the same
// session check as every page read.
export const loadDiarySettings = cache((locale: AppLocale, id: string) =>
  load(locale, id, readDiarySettings),
);
export const loadBookingTemplates = cache((locale: AppLocale, id: string) =>
  load(locale, id, (accessToken) => readBookingTemplates(accessToken)),
);

// The same for the card on "חיבורים", which is drawn without it too.
export const loadDiaryDraftIfRead = cache((locale: AppLocale, id: string) =>
  optional(locale, id, async ({ accessToken }) => {
    const result = await readDraftStatus(accessToken, id, { timeoutMs: COUNT_TIMEOUT_MS });
    return result.status === "ok" ? result.draft : null;
  }),
);

// The gift of a regular customer (T373): its rule and the terms code suggests, both for any member.
export const loadGiftRule = cache((locale: AppLocale, id: string) =>
  load(locale, id, readGiftRule),
);
export const loadGiftTerms = cache((locale: AppLocale, id: string) =>
  load(locale, id, readGiftTerms),
);

// Who waits for a time, compared with the free times as they are now (T394).
export const loadWaitlist = cache((locale: AppLocale, id: string) =>
  load(locale, id, readWaitlist),
);

// The draft of our diary (T351); for the owner and an administrator only, as the API says.
export const loadDiaryDraft = cache((locale: AppLocale, id: string) =>
  load(locale, id, readDraftStatus),
);

// Our own diary (T348, T349): everyone, and the time off and the appointments between two instants (ISO, so React
// `cache` can tell the calls apart).
export const loadDiaryStaff = cache((locale: AppLocale, id: string) =>
  load(locale, id, readDiaryStaff),
);
export const loadDiaryTimeOff = cache((locale: AppLocale, id: string, from: string, to: string) =>
  load(locale, id, (accessToken, businessId) =>
    readTimeOff(accessToken, businessId, new Date(from), new Date(to)),
  ),
);

export const loadDiaryAppointments = cache(
  (locale: AppLocale, id: string, from: string, to: string) =>
    load(locale, id, (accessToken, businessId) =>
      readAppointments(accessToken, businessId, new Date(from), new Date(to)),
    ),
);

// The reads a page can be drawn without. Whatever goes wrong is null, and never a redirect or a 404 of its
// own: the reads above have already decided those for the page.
export async function optional<T>(
  locale: AppLocale,
  id: string,
  read: (session: Session) => Promise<T | null>,
): Promise<T | null> {
  try {
    return await read(await requireUser(locale, `/businesses/${id}`));
  } catch (error) {
    if (error instanceof AuthUnavailableError) return null;
    throw error;
  }
}

// One read of the API a page can be drawn without, bounded: its value, or null.
export const optionalValue = <R extends { status: string }, T>(
  locale: AppLocale,
  id: string,
  timeoutMs: number,
  read: (accessToken: string, options: { timeoutMs: number }) => Promise<R>,
  pick: (ok: Extract<R, { status: "ok" }>) => T,
) =>
  optional<T>(locale, id, async ({ accessToken }) => {
    const result = await read(accessToken, { timeoutMs });
    return result.status === "ok" ? pick(result as Extract<R, { status: "ok" }>) : null;
  });

// Every page of a business waits for this number, so it does not wait for long.
export const COUNT_TIMEOUT_MS = 2000;

// How many suggestions wait for a decision, for the sidebar.
export const loadWaitingCount = cache((locale: AppLocale, id: string) =>
  optional(locale, id, async ({ accessToken }) => {
    const result = await countWaiting(accessToken, id, { timeoutMs: COUNT_TIMEOUT_MS });
    return result.status === "ok" ? result.waiting : null;
  }),
);

// The customers who wait for a person, newest first, for "סקירה"'s card (T366). Null is "not known".
export const loadWaitingInbox = cache((locale: AppLocale, id: string) =>
  optional(locale, id, async ({ accessToken }) => {
    const query = { filter: "paused", cursor: null } as const;
    const result = await readInbox(accessToken, id, query, { timeoutMs: COUNT_TIMEOUT_MS });
    return result.status === "ok" ? result.page : null;
  }),
);

// How many wait, for the sidebar's badge as it is first drawn (T360): the number alone (T380), as every page asks for it.
export const loadWaitingChats = cache((locale: AppLocale, id: string) =>
  optional(locale, id, async ({ accessToken }) => {
    const result = await countWaitingChats(accessToken, id, { timeoutMs: COUNT_TIMEOUT_MS });
    return result.status === "ok" ? result.waiting : null;
  }),
);

// Google or our diary, for the sidebar and the switch. Null is "could not be read": the sidebar then has no entry for
// our diary, and the switch says it could not check. It does not wait for long either.
export const loadDiaryUse = cache((locale: AppLocale, id: string) =>
  optional(locale, id, async ({ accessToken }) => {
    const result = await readDiaryMode(accessToken, id, { timeoutMs: COUNT_TIMEOUT_MS });
    return result.status === "ok"
      ? { mode: result.mode, paused: result.paused, waitlist: result.waitlist }
      : null;
  }),
);
export const loadDiaryMode = async (locale: AppLocale, id: string) =>
  (await loadDiaryUse(locale, id))?.mode ?? null;

// What waits, where the entries came from and the last changes, with whose eyes: `userId` tells a person's own
// changes from the others'. Null is "could not be read", which is not "there is nothing".
export type Review = { proposals: Proposals; userId: string };
export const loadReview = cache((locale: AppLocale, id: string) =>
  optional<Review>(locale, id, async ({ accessToken, claims }) => {
    const result = await readProposals(accessToken, id);
    return result.status === "ok" ? { proposals: result.proposals, userId: claims.sub } : null;
  }),
);

// The two fixed texts of the setup agent's suggestion (T211), which tell a standard suggestion from one the owner's words
// made. Null is "could not be read": no suggestion is marked, and the page is drawn as it is.
export const loadPreferenceDefaults = cache((locale: AppLocale, id: string) =>
  optional(locale, id, async ({ accessToken }) => {
    const result = await readPreferenceDefaults(accessToken, id, { timeoutMs: COUNT_TIMEOUT_MS });
    return result.status === "ok" ? result.defaults : null;
  }),
);

// The uploaded documents (T206), for the sources tab and the setup's sources step. Null is "could not be read",
// which the screen says, and is not "there are none".
export const loadSources = cache((locale: AppLocale, id: string) =>
  optional<SourceView[]>(locale, id, async ({ accessToken }) => {
    const result = await readSources(accessToken, id);
    return result.status === "ok" ? result.sources : null;
  }),
);

// Where the website form starts in the setup's sources step: the Brain's website when it plainly is an address, else
// nothing. The page can be drawn without it (the owner types the address), so a failed read is the empty string.
export const loadWebsiteGuess = cache(async (locale: AppLocale, id: string) => {
  const guess = await optional<string>(locale, id, async ({ accessToken }) => {
    const result = await readBrain(accessToken, id, { timeoutMs: COUNT_TIMEOUT_MS });
    return result.status === "ok" ? prefillAddress(result.brain.location?.website) : null;
  });
  return guess ?? "";
});

// The publish view as the banner of the "מוח עסקי" pages reads it (T363). Null on any failure: the page is drawn all
// the same, and the banner claims nothing.
export const loadBannerView = cache((locale: AppLocale, id: string) =>
  optional(locale, id, async ({ accessToken }) => {
    const result = await readPublishView(accessToken, id);
    return result.status === "ok" ? result.view : null;
  }),
);

// The simulations of the draft, for "פרסום": the latest one, which it follows while its condition says one is running
// (T363), and whether a short test will do (T369). Null: could not be read, and the page is as it was read, until a reload.
export const loadSimulationOverview = cache((locale: AppLocale, id: string) =>
  optional(locale, id, async ({ accessToken }) => {
    const result = await readOverview(accessToken, id);
    return result.status === "ok" ? result.overview : null;
  }),
);

// The locale and the checked, lower-case id of a page under `/businesses/<id>`, or its 404.
export async function businessParams(
  params: Promise<{ locale: string; id: string }>,
): Promise<{ locale: AppLocale; id: string }> {
  const { locale, id: rawId } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const id = parseBusinessId(rawId);
  if (id === null) notFound();
  return { locale, id };
}

// What every details page shows: the business, its Brain, and the version customers are answered from.
// One of them missing is the page's error state.
export async function loadDetails(locale: AppLocale, id: string) {
  const business = await loadBusiness(locale, id);
  if (business.status === "error") return business;
  const [brain, live] = await Promise.all([loadBrain(locale, id), loadLiveVersion(locale, id)]);
  if (brain.status === "error") return brain;
  if (live.status === "error") return live;
  return {
    status: "ok" as const,
    business: business.business,
    brain: brain.brain,
    live: live.live,
  };
}

// The details pages that draw the banner, which also say whether something waits to be published (T363).
export async function loadBrainPage(locale: AppLocale, id: string) {
  const [details, publish] = await Promise.all([
    loadDetails(locale, id),
    loadBannerView(locale, id),
  ]);
  return details.status === "error" ? details : { ...details, publish };
}
