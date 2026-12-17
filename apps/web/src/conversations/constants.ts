// What the browser and the server share about "שיחות": the filters of the list and the reply's limit. Kept apart from
// `api/conversations.ts`, which is server-only.

// The filters of the list: the two the owner reads ("ממתינות לך", "שאלה ללא מענה") and everything.
export const FILTERS = ["all", "paused", "unanswered"] as const;
export type InboxFilter = (typeof FILTERS)[number];

// The reply's limit, the provider's (`MessagingCapabilities().text_chars`): the box stops there, the API decides again.
export const REPLY_MAX_CHARS = 4096;

// How the screen watches a reply that is still on its way (`watch.ts`): the page is drawn again every REFRESH_MS, at most
// MAX_REFRESHES times (a minute). The web app has no per-screen setting mechanism (its limits are constants in the file of
// the part that uses them, as the relay's), so the two live here, in the one place the screen's numbers are kept; the
// watch takes them as defaults and a test passes its own.
export const REFRESH_MS = 3000;
export const MAX_REFRESHES = 20;
