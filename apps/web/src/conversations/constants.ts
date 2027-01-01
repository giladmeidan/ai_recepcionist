// What the browser and the server share about "שיחות": the filters of the list and the reply's limit. Kept apart from
// `api/conversations.ts`, which is server-only.

// The filters of the list: the two the owner reads ("ממתינות לך", "שאלה ללא מענה"), everything, and (T321) the contacts
// she blocked ("חסומים"), who are in none of the other three.
export const FILTERS = ["all", "paused", "unanswered", "blocked"] as const;
export type InboxFilter = (typeof FILTERS)[number];

// The reasons an owner may give for a block (T321): a fixed list, never free text; none is allowed. The API's own four
// codes (`BlockRequest`); the screen words them under `Conversations.block.reasons`.
export const BLOCK_REASONS = ["spam", "abuse", "not_a_customer", "other"] as const;
export type BlockReason = (typeof BLOCK_REASONS)[number];

// The reply's limit, the provider's (`MessagingCapabilities().text_chars`): the box stops there, the API decides again.
export const REPLY_MAX_CHARS = 4096;

// How often "how many customers wait" is asked (T360, `poller.ts`): for the sidebar's badge, and by the open "שיחות"
// before it draws itself again.
export const BADGE_REFRESH_MS = 30_000;
export const INBOX_REFRESH_MS = 15_000;
// How often "סקירה" draws itself again (T366): each draw is about 12 reads, and 45 s still shows a customer who asks for
// a person within the 65 s the task allows.
export const OVERVIEW_REFRESH_MS = 45_000;

// How the screen watches a reply that is still on its way (`watch.ts`): the page is drawn again every REFRESH_MS, at most
// MAX_REFRESHES times (a minute). The web app has no per-screen setting mechanism (its limits are constants in the file of
// the part that uses them, as the relay's), so the two live here, in the one place the screen's numbers are kept; the
// watch takes them as defaults and a test passes its own.
export const REFRESH_MS = 3000;
export const MAX_REFRESHES = 20;

// The search of the list (T367): how long after the last typed character it is asked, and the API's own limit on the words.
export const SEARCH_PAUSE_MS = 300;
export const QUERY_MAX_CHARS = 100;
