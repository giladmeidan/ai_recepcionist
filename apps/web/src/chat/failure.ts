import type { components } from "@aibos/api-contracts";

// What can go wrong with a turn or a send, and the key of its words under `Playground.failure.*` and
// `Playground.refusal.*`. `satisfies Record<...>` makes `tsc` fail when the contract gains a code that has no
// entry here, and `failure.test.ts` checks the keys exist in both catalogues.
type Schemas = components["schemas"];
type Failure = NonNullable<Schemas["TurnView"]["failure_code"]>;
export type FailureCode = Failure;
export type ApiErrorCode = Schemas["ErrorCode"];

// A turn that ended `failed` (the customer's message is kept; nothing else was lost). The words say what the
// owner can do, never what the provider said.
export const FAILURE_WORDS = {
  model_overloaded: "busy",
  model_timeout: "slow",
  model_rate_limited: "busy",
  model_refused: "refused",
  model_truncated: "tooLong",
  model_invalid_output: "invalidOutput",
  model_unavailable: "unavailable",
  budget_exhausted: "budget",
  // T320: one WhatsApp customer's own limits (spend, parts, replies) read as the usage cap; the same text sent
  // again is not answered on purpose, which is the existing "refused" words. Only a WhatsApp chat has them.
  contact_budget: "budget",
  contact_parts: "budget",
  contact_cap: "budget",
  duplicate: "refused",
  // T309: a WhatsApp chat paused by a handoff takes her messages as silent records; the words say a person has it.
  paused: "paused",
  model_error: "error",
  turn_timeout: "slow",
  too_many_steps: "tooManySteps",
  unconfirmed_action: "unconfirmedAction",
  interrupted: "interrupted",
  internal_error: "error",
} as const satisfies Record<FailureCode, string>;

// Codes that are the relay's own (`relay.ts`). A code that is in none of the tables is "unavailable"
// (`refusalOf`), so a newer API never leaves the page without words.
export type RelayErrorCode =
  | "forbidden_origin"
  | "bad_request"
  | "unsupported_media_type"
  | "payload_too_large"
  | "api_unreachable"
  | "upstream_error";

// A send that was refused before a turn was stored: nothing was stored, so the typed text stays.
export type RefusalKind =
  | "gone"
  | "full"
  | "busy"
  | "modelUnavailable"
  | "notPublished"
  | "signedOut"
  | "invalidText"
  | "overloaded"
  // T309: "שיחות" words these four itself (`Conversations.refusal.*`); a send in the playground never meets them.
  | "notPaused"
  | "windowClosed"
  | "alreadyPaused"
  | "chatOver"
  // T321: the chat's customer is blocked; "שיחות" words it (`Conversations.refusal.contactBlocked`).
  | "contactBlocked"
  | "unavailable";

// T309: the four refusals of a write to a WhatsApp chat in "שיחות" (the chat is not paused, its 24-hour window is closed,
// it is paused already, or it is over: given back, or her newest is another). Nothing was stored. The screen words them
// itself (`Conversations.refusal.*`); a send in the playground never meets them.
export const CHAT_REFUSAL_OF = {
  not_paused: "notPaused",
  window_closed: "windowClosed",
  already_paused: "alreadyPaused",
  chat_over: "chatOver",
  contact_blocked: "contactBlocked",
} as const satisfies Partial<Record<ApiErrorCode, RefusalKind>>;

export const REFUSAL_OF: Record<ApiErrorCode | RelayErrorCode, RefusalKind> = {
  not_found: "gone",
  conversation_full: "full",
  turn_in_progress: "busy",
  receptionist_busy: "overloaded",
  model_unavailable: "modelUnavailable",
  not_published: "notPublished",
  // T368: a refusal of starting a chat on the draft; a send never meets it.
  draft_not_ready: "unavailable",
  unauthenticated: "signedOut",
  validation_error: "invalidText",
  bad_request: "invalidText",
  payload_too_large: "invalidText",
  // T051: a body over the API's cap reads as text that is too long; a limit on this account's pace or businesses
  // has its own words on its own screen (the create form), a send in the playground never meets them.
  request_too_large: "invalidText",
  rate_limited: "unavailable",
  business_limit_reached: "unavailable",
  forbidden: "unavailable",
  method_not_allowed: "unavailable",
  http_error: "unavailable",
  internal_error: "unavailable",
  database_unavailable: "unavailable",
  auth_unavailable: "unavailable",
  duplicate_entry: "unavailable",
  entry_limit_reached: "unavailable",
  undo_refused: "unavailable",
  proposal_decided: "unavailable",
  proposal_changed: "unavailable",
  proposal_incomplete: "unavailable",
  publish_refused: "unavailable",
  state_move_refused: "unavailable",
  none_refused: "unavailable",
  // T206: the document upload's own codes get their words on the sources screen (step 4); a send
  // in the playground never meets them.
  unavailable: "unavailable",
  file_empty: "unavailable",
  file_too_large: "unavailable",
  file_too_long: "unavailable",
  file_is_image: "unavailable",
  file_no_text: "unavailable",
  file_encrypted: "unavailable",
  file_type_unsupported: "unavailable",
  file_unreadable: "unavailable",
  upload_limit: "unavailable",
  // T207: the website reading's own codes get their words on the sources screen (step 4).
  address_invalid: "unavailable",
  website_in_progress: "unavailable",
  // T211: the receptionist settings' own failure gets its words on that screen (step 2).
  model_failed: "unavailable",
  // T211: a second press of the settings' suggestion button; the receptionist's turns never meet it.
  preferences_suggest_busy: "unavailable",
  // T306: the simulation's own codes get their words on its screen (step 5); a send in the
  // playground never meets them.
  simulation_running: "unavailable",
  simulation_not_ready: "unavailable",
  simulation_cap_reached: "unavailable",
  // T455: the billing preview's own code; a send in the playground never meets it.
  billing_not_rateable: "unavailable",
  // T347: the booking diary's own codes get their words on its screens (T348, T349); a send in the
  // playground never meets them.
  diary_off: "unavailable",
  diary_mode_refused: "unavailable",
  // T354: the words for these are the switch page's.
  diary_switch_refused: "unavailable",
  diary_paused: "unavailable",
  waitlist_off: "unavailable",
  waitlist_gone: "unavailable",
  time_taken: "unavailable",
  time_not_free: "unavailable",
  appointment_state: "unavailable",
  diary_draft_unchecked: "unavailable",
  no_phone: "unavailable",
  ...CHAT_REFUSAL_OF,
  forbidden_origin: "unavailable",
  unsupported_media_type: "unavailable",
  api_unreachable: "unavailable",
  upstream_error: "unavailable",
};

export function refusalOf(code: unknown): RefusalKind {
  return typeof code === "string" && Object.hasOwn(REFUSAL_OF, code)
    ? REFUSAL_OF[code as keyof typeof REFUSAL_OF]
    : "unavailable";
}

export type FailureWords = (typeof FAILURE_WORDS)[FailureCode];

export function failureWords(code: FailureCode | null | undefined): FailureWords {
  return code != null && Object.hasOwn(FAILURE_WORDS, code) ? FAILURE_WORDS[code] : "error";
}

// A send that was refused with this code (null: no envelope at all): did the API possibly get the message
// and store it? The relay's "nothing answered" and "the answer was not ours" can come after the API committed
// the message, and so can the API's own `database_unavailable` (T383: the answer starts before the request's
// own session opens), so a second try must be the same message (the same key): it gets the stored turn, and a
// key that stored nothing sends as usual. Any other code the API itself sent, or one the relay sent before it
// called, means nothing was stored.
export function isUnclear(code: string | null): boolean {
  return (
    code === null ||
    code === "api_unreachable" ||
    code === "upstream_error" ||
    code === "database_unavailable"
  );
}
