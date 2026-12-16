// What the browser and the server share about "שיחות": the filters of the list and the reply's limit. Kept apart from
// `api/conversations.ts`, which is server-only.

// The filters of the list: the two the owner reads ("ממתינות לך", "שאלה ללא מענה") and everything.
export const FILTERS = ["all", "paused", "unanswered"] as const;
export type InboxFilter = (typeof FILTERS)[number];

// The reply's limit, the provider's (`MessagingCapabilities().text_chars`): the box stops there, the API decides again.
export const REPLY_MAX_CHARS = 4096;
