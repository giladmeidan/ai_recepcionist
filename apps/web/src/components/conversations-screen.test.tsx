// The screen of "שיחות" (T309, criterion 18): every state it draws, in both languages, for the owner who writes and for a
// viewer who only reads. The app has no DOM test environment, so what is drawn is checked from the markup (as
// `simulation-screen.test.tsx` does); the forms' answers are in `conversations/actions.test.ts`, the real browser at 375
// and 1440 px in `tests/e2e/conversations.spec.ts`.
import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID } from "../test-support/businesses";

const form = vi.hoisted(() => ({ state: { status: "idle" } as unknown }));
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useActionState: (action: unknown) => [form.state, action, false],
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ refresh: vi.fn(), replace: vi.fn() }),
}));
vi.mock("../conversations/actions", () => ({
  replyAction: "REPLY",
  resumeAction: "RESUME",
  takeOverAction: "TAKE_OVER",
  blockAction: "BLOCK",
  unblockAction: "UNBLOCK",
}));

import { CHAT_REFUSAL_OF } from "../chat/failure";
import type { InboxDetail, InboxPage, InboxRow } from "../api/conversations";
import type { Reveal } from "../conversations/reveal";
import { NON_TEXT_MARKER, WINDOW_CLOSED_MARKER } from "../conversations/view";
import { CustomerNumber } from "./conversations-number";
import { SearchStatus, type Found } from "./conversations-search";
import { ConversationsScreen, type ConversationsScreenProps } from "./conversations-screen";

const CHAT = "55555555-5555-4555-8555-555555555555";
const OLD = "77777777-7777-4777-8777-777777777777";
const CONTACT = "88888888-8888-4888-8888-888888888888";
const COUNTS = {
  chats: 1,
  bookings: 0,
  messages_taken: 0,
  leads: 0,
  handoffs: 1,
  unanswered: 0,
  failed_turns: 0,
  refused_tools: 0,
};

const row = (over: Record<string, unknown> = {}): InboxRow =>
  ({
    contact_id: CONTACT,
    conversation_id: CHAT,
    cost_usd: 0.0123,
    counts: COUNTS,
    last_message_at: "2026-12-17T10:05:00Z",
    last_message_kind: "text",
    last_message_preview: "יש מישהו שיכול לענות לי?",
    outcome: "paused",
    paused: true,
    blocked: false,
    phone_last4: "2231",
    customer_name: null,
    started_at: "2026-12-17T10:00:00Z",
    ...over,
  }) as InboxRow;
const page = (rows: InboxRow[], over: Record<string, unknown> = {}): InboxPage =>
  ({
    rows,
    next_cursor: null,
    totals: {
      contacts: rows.length,
      waiting: rows.filter((r) => r.paused).length,
      unanswered: 0,
      blocked: 0,
    },
    ...over,
  }) as InboxPage;

const turn = (n: number, over: Record<string, unknown> = {}) => ({
  turn: n,
  at: `2026-12-17T10:0${n}:00Z`,
  customer_text: "אני רוצה לדבר עם בן אדם",
  greeting: null,
  state: "replied",
  failure_code: null,
  actions: [],
  reply: {
    outcome: "handed_off",
    parts: [{ type: "text", text: "העברתי לצוות" }],
    facts: [],
    dropped_facts: 0,
    held_back: 0,
  },
  ...over,
});
const staff = (status: string, over: Record<string, unknown> = {}) => ({
  id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  author_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
  conversation_id: CHAT,
  created_at: "2026-12-17T10:01:30Z",
  text: "היי, כאן הצוות. איך אפשר לעזור?",
  delivery_status: status,
  delivery_status_at: "2026-12-17T10:03:40Z",
  delivery_error_code: null,
  ...over,
});
const detail = (over: Record<string, unknown> = {}): InboxDetail =>
  ({
    blocked: false,
    block: null,
    block_history: [],
    held_messages: [],
    newest_chat: true,
    bookings: [],
    contact_id: CONTACT,
    conversation_id: CHAT,
    cost_usd: 0.0123,
    handoffs: [
      {
        id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
        reason: "customer_requested",
        summary: "בקשה לדבר עם אדם",
        created_at: "2026-12-17T10:01:00Z",
      },
    ],
    leads: [],
    live: true,
    messages_taken: [],
    other_chats: [
      {
        conversation_id: CHAT,
        started_at: "2026-12-17T10:00:00Z",
        outcome: "paused",
        current: true,
      },
    ],
    outcome: "paused",
    paused: true,
    phone_last4: "2231",
    customer_name: null,
    resumed: false,
    staff_replies: [],
    started_at: "2026-12-17T10:00:00Z",
    turns: [
      turn(1),
      turn(2, {
        customer_text: "יש מישהו?",
        state: "failed",
        failure_code: "paused",
        reply: null,
      }),
      turn(3, {
        customer_text: NON_TEXT_MARKER,
        state: "failed",
        failure_code: "paused",
        reply: null,
      }),
    ],
    version: 12,
    window_closes_at: "2026-12-18T10:04:00Z",
    window_open: true,
    ...over,
  }) as InboxDetail;

const held = (n: number, over: Record<string, unknown> = {}) => ({
  id: `99999999-9999-4999-8999-99999999999${n}`,
  at: `2026-12-17T11:0${n}:00Z`,
  kind: "text",
  text: `הודעה בזמן חסימה ${n}`,
  ...over,
});
const period = (n: number, over: Record<string, unknown> = {}) => ({
  id: `66666666-6666-4666-8666-66666666666${n}`,
  blocked_at: `2026-12-1${n}T09:00:00Z`,
  blocked_by_you: true,
  reason: "spam",
  unblocked_at: null,
  unblocked_by_you: null,
  ...over,
});
const blockedDetail = (over: Record<string, unknown> = {}) => {
  const open = period(7);
  return detail({
    blocked: true,
    block: open,
    block_history: [open],
    held_messages: [held(1), held(2, { kind: "audio", text: null })],
    ...over,
  });
};

const props = (over: Partial<ConversationsScreenProps> = {}): ConversationsScreenProps => ({
  businessId: ID,
  timeZone: "Asia/Jerusalem",
  manage: true,
  page: page([row()]),
  query: { filter: "all", cursor: null },
  chosen: CHAT,
  detail: detail(),
  detailProblem: null,
  redraw: vi.fn(),
  ...over,
});

const draw = (
  locale: "he" | "en",
  p: ConversationsScreenProps,
  state: unknown = { status: "idle" },
) => {
  form.state = state;
  return html(locale, <ConversationsScreen {...p} />);
};
const LOCALES = ["he", "en"] as const;
const prefix = (locale: "he" | "en") => (locale === "he" ? "" : "/en");

// The words on the page: the markup without its tags, its attributes and its entities.
const wordsOf = (out: string) =>
  out
    .replace(/<script[\s\S]*?<\/script>/g, " ")
    .replace(/<[^>]*>/g, " ")
    .replaceAll("&#x27;", "'")
    .replace(/&[a-z]+;/g, " ");

describe.each(LOCALES)("the screen of שיחות in %s", (locale) => {
  const t = catalogues[locale].Conversations;

  it("a paused chat for an owner: the list marks it, the banner says so, the transcript marks the silent records, the box and the two buttons", () => {
    const out = draw(locale, props());
    expect(out).toContain(`>${esc(t.title)}</h1>`);
    // The list: the chosen row is current, marked as waiting, with the masked number.
    expect(out).toMatch(/<a [^>]*aria-current="true"[^>]*data-paused="true"/);
    expect(out).toContain(`href="${prefix(locale)}/businesses/${ID}/conversations?chat=${CHAT}"`);
    expect(out).toContain(`${esc(t.list.waitingBadge)}</span>`);
    expect(out).toContain("•••-2231");
    expect(out).toMatch(
      new RegExp(
        `<span class="sr-only">${esc(t.detail.title)} </span><span class="[^"]*"><span class="[^"]*"><bdi dir="ltr" class="tabular-nums">•••-2231</bdi>`,
      ),
    );
    expect(out).toContain("יש מישהו שיכול לענות לי?");
    // The filters: three tabs with their counts, the one shown current.
    expect(out).toContain(`aria-label="${esc(t.list.filtersLabel)}"`);
    expect(out).toContain(`href="${prefix(locale)}/businesses/${ID}/conversations?filter=paused"`);
    expect(out).toContain(
      `href="${prefix(locale)}/businesses/${ID}/conversations?filter=unanswered"`,
    );
    // The banner and the window.
    expect(out).toContain(`data-banner="paused"`);
    expect(out).toContain(esc(t.banner.pausedTitle));
    // The transcript: her handoff reply, two silent records (one a voice note), each marked.
    expect(out).toContain("העברתי לצוות");
    expect(out.match(/data-silent="true"/g)).toHaveLength(2);
    expect(out).toContain(esc(t.chat.silent));
    expect(out).toContain(esc(t.chat.nonText));
    expect(out).not.toContain(NON_TEXT_MARKER);
    // The controls of an owner on a paused chat with an open window.
    expect(out).toContain("data-conversation-reply");
    expect(out).toContain(`>${esc(t.reply.label)}</label>`);
    expect(out).toContain(`maxLength="4096"`);
    expect(out).toContain("data-conversation-resume");
    expect(out).toContain(esc(t.resume.button));
    expect(out).not.toContain("data-conversation-takeover");
    // The outcome card: the handoff's reason and its summary, and the version.
    expect(out).toContain(esc(t.outcomeCard.reason.customer_requested));
    expect(out).toContain("בקשה לדבר עם אדם");
    expect(out).toContain(esc(t.outcomeCard.versionValue.replace("{version}", "12")));
  });

  it("says that the customer moved or cancelled an appointment, each with its status (T353)", () => {
    const changed = (turnNumber: number, result: string) =>
      turn(turnNumber, {
        actions: [
          {
            tool: "change_booking",
            version: 1,
            result,
            result_id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
            repeat: false,
          },
        ],
      });
    const out = draw(
      locale,
      props({ detail: detail({ turns: [changed(1, "moved"), changed(2, "cancelled")] }) }),
    );
    const actions = catalogues[locale].Playground.actions;
    for (const result of ["moved", "cancelled"] as const) {
      expect(out).toContain(esc(actions[result]));
      expect(out).toContain(`${esc(actions.status[result])}</span>`);
    }
    expect(out).not.toContain(esc(actions.other));
  });

  it("a viewer sees the same chat and no control at all: no box, no resume, no take-over, and a line that says why", () => {
    const out = draw(locale, props({ manage: false }));
    expect(out).toContain(esc(t.viewerOnly));
    expect(out).toContain(esc(t.banner.viewerNote));
    expect(out).toContain("העברתי לצוות");
    expect(out).not.toContain("<form");
    expect(out).not.toContain("<textarea");
    expect(out).not.toContain(esc(t.resume.button));
    expect(out).not.toContain(esc(t.takeOver.button));
    // And not on a chat that could be taken over either.
    const free = draw(
      locale,
      props({ manage: false, detail: detail({ paused: false, outcome: "answered" }) }),
    );
    expect(free).not.toContain("<form");
    expect(free).not.toContain(esc(t.takeOver.button));
  });

  it("every delivery status of a staff reply has its words, and a reply the window stopped says so", () => {
    for (const status of [
      "queued",
      "pending",
      "sent",
      "delivered",
      "read",
      "failed",
      "unknown",
    ] as const) {
      const out = draw(locale, props({ detail: detail({ staff_replies: [staff(status)] }) }));
      expect(out).toContain(`data-delivery="${status}"`);
      expect(out).toContain(`>${esc(t.delivery[status])}</span>`);
      expect(out).toContain("היי, כאן הצוות. איך אפשר לעזור?");
      expect(out).toContain(esc(t.chat.staff));
    }
    const closed = draw(
      locale,
      props({
        detail: detail({
          staff_replies: [staff("failed", { delivery_error_code: "window_closed_at_send" })],
        }),
      }),
    );
    expect(closed).toContain(`data-delivery="windowClosedAtSend"`);
    expect(closed).toContain(esc(t.delivery.windowClosedAtSend));
  });

  it("the greeting the customer got is drawn before the reply or the failure that followed it, and only there", () => {
    const greeting = "שלום, אני המזכירה הדיגיטלית של מספרת דנה.";
    const count = (out: string) => out.split(greeting).length - 1;
    const replied = draw(
      locale,
      props({ detail: detail({ turns: [turn(1, { greeting }), turn(2, { greeting: null })] }) }),
    );
    expect(count(replied)).toBe(1);
    expect(replied.indexOf(greeting)).toBeLessThan(replied.indexOf("העברתי לצוות"));
    const failed = draw(
      locale,
      props({
        detail: detail({
          turns: [
            turn(1, { greeting, state: "failed", failure_code: "model_timeout", reply: null }),
          ],
        }),
      }),
    );
    expect(count(failed)).toBe(1);
    expect(failed.indexOf(greeting)).toBeLessThan(failed.indexOf(esc(t.chat.failed)));
  });

  it("the team's reply sits between the turns by time", () => {
    const out = draw(locale, props({ detail: detail({ staff_replies: [staff("sent")] }) }));
    const at = (text: string) => out.indexOf(text);
    expect(at("העברתי לצוות")).toBeLessThan(at("היי, כאן הצוות"));
    expect(at("היי, כאן הצוות")).toBeLessThan(at("יש מישהו?"));
  });

  it("a paused chat whose window has closed: the notice in place of the box, and the way to give it back", () => {
    const out = draw(
      locale,
      props({ detail: detail({ window_open: false, window_closes_at: null }) }),
    );
    expect(out).toContain(esc(t.banner.windowClosedTitle));
    expect(out).not.toContain("data-conversation-reply");
    expect(out).not.toContain("<textarea");
    expect(out).toContain("data-conversation-resume");
  });

  it("an active chat with its window open offers the take-over, and nothing else", () => {
    const out = draw(
      locale,
      props({ detail: detail({ paused: false, outcome: "answered", handoffs: [] }) }),
    );
    expect(out).toContain("data-conversation-takeover");
    expect(out).toContain(esc(t.takeOver.button));
    expect(out).not.toContain("data-conversation-resume");
    expect(out).not.toContain("data-conversation-reply");
    expect(out).not.toContain(`data-banner="paused"`);
    expect(out).toContain(esc(t.outcomeCard.noHandoff));
  });

  it("a chat given back says the next message starts a new one, and offers no control; one that is over offers none either", () => {
    const resumed = draw(
      locale,
      props({
        detail: detail({ paused: false, resumed: true, live: false, outcome: "handed_off" }),
      }),
    );
    expect(resumed).toContain(`data-banner="resumed"`);
    expect(resumed).toContain(esc(t.banner.resumed));
    // Only the question of "חסימת איש קשר" in the details is a form: no box, no header control.
    expect(resumed.match(/<form /g)).toHaveLength(1);
    for (const control of ["reply", "resume", "takeover"]) {
      expect(resumed).not.toContain(`data-conversation-${control}`);
    }
    const over = draw(locale, props({ detail: detail({ paused: false, live: false }) }));
    expect(over.match(/<form /g)).toHaveLength(1);
  });

  it("a message after the window and a customer with no number are said in words", () => {
    const out = draw(
      locale,
      props({
        page: page([
          row({ phone_last4: null, last_message_preview: null, last_message_kind: "audio" }),
        ]),
        detail: detail({
          phone_last4: null,
          turns: [
            turn(1, {
              customer_text: WINDOW_CLOSED_MARKER,
              state: "failed",
              failure_code: "paused",
              reply: null,
            }),
          ],
        }),
      }),
    );
    expect(out).toContain(esc(t.list.noNumber));
    expect(out).toContain(esc(t.kind.audio));
    expect(out).toContain(esc(t.chat.lateText));
    expect(out).not.toContain(WINDOW_CLOSED_MARKER);
  });

  it("the outcome card holds the messages taken, the leads, the bookings and the other chats, each a link or text", () => {
    const out = draw(
      locale,
      props({
        detail: detail({
          messages_taken: [
            {
              id: "m1",
              customer_name: "דנה",
              phone: "0541234567",
              phone_last4: "4567",
              message: "תחזרו אליי",
              created_at: "2026-12-17T10:02:00Z",
            },
          ],
          leads: [
            {
              id: "l1",
              customer_name: "רוני",
              phone: "0527654321",
              phone_last4: "4321",
              service_name: "תספורת",
              note: "מעוניינת בתור",
              created_at: "2026-12-17T10:02:00Z",
            },
          ],
          bookings: [
            {
              id: "b1",
              conversation_id: CHAT,
              service_name: "צבע",
              starts_at: "2026-12-20T08:00:00Z",
              ends_at: "2026-12-20T09:00:00Z",
              customer_name: "דנה",
              created_at: "2026-12-17T10:02:00Z",
            },
          ],
          other_chats: [
            {
              conversation_id: CHAT,
              started_at: "2026-12-17T10:00:00Z",
              outcome: "paused",
              current: true,
            },
            {
              conversation_id: OLD,
              started_at: "2026-12-10T10:00:00Z",
              outcome: "booked",
              current: false,
            },
          ],
        }),
      }),
    );
    expect(out).toContain(esc(t.outcomeCard.messagesTaken));
    expect(out).toContain("תחזרו אליי");
    expect(out).toContain(esc(t.outcomeCard.leads));
    expect(out).toContain("מעוניינת בתור");
    expect(out).toContain(esc(t.outcomeCard.bookings));
    expect(out).toContain("צבע");
    expect(out).toContain(`href="${prefix(locale)}/businesses/${ID}/conversations?chat=${OLD}"`);
    expect(out).toContain(esc(t.outcome.booked));
  });

  it("a page with a next page links to it, and a later page links back to the start", () => {
    const first = draw(locale, props({ page: page([row()], { next_cursor: "abc_-123" }) }));
    expect(first).toContain(`conversations?cursor=abc_-123`);
    expect(first).toContain(esc(t.list.next));
    expect(first).not.toContain(esc(t.list.first));
    const later = draw(locale, props({ query: { filter: "paused", cursor: "abc_-123" } }));
    expect(later).toContain(esc(t.list.first));
  });

  it("the counts of a customer are written as words, only the ones that are not zero", () => {
    const out = draw(
      locale,
      props({
        page: page([
          row({
            paused: false,
            outcome: "booked",
            counts: { ...COUNTS, chats: 3, bookings: 2, handoffs: 0, unanswered: 1 },
          }),
        ]),
      }),
    );
    expect(out).toContain(locale === "he" ? "3 שיחות" : "3 chats");
    expect(out).toContain(locale === "he" ? "2 תורים" : "2 appointments");
    expect(out).toContain(locale === "he" ? "שאלה אחת ללא מענה" : "1 unanswered question");
    expect(out).not.toContain(locale === "he" ? "0 תקלות" : "0 problems");
    expect(out).toContain(esc(t.outcome.booked));
    expect(out).not.toContain(`data-paused="true"`);
  });

  it("empty: no customer yet, no customer of the filter, and a chat that is gone or cannot be read", () => {
    const none = draw(locale, props({ page: page([]), chosen: null, detail: null }));
    expect(none).toContain(esc(t.list.emptyTitle));
    expect(none).toContain(esc(t.detail.none));
    // T327: customers in the list and none chosen: no chat opens by itself, the panel asks to choose one.
    const unchosen = draw(locale, props({ chosen: null, detail: null }));
    expect(unchosen).toContain(esc(t.detail.choose));
    expect(unchosen).not.toContain(esc(t.detail.none));
    // ...and nothing else beside the list: no details panel, and the chat's place is no card.
    expect(unchosen).not.toContain('data-panel="details"');
    expect(unchosen).toMatch(/data-panel="chat" data-empty="true" class="[^"]*hidden[^"]*"/);
    expect(unchosen).not.toMatch(/data-panel="chat" data-empty="true" class="[^"]*bg-card/);
    const filtered = draw(
      locale,
      props({
        page: page([]),
        query: { filter: "paused", cursor: null },
        chosen: null,
        detail: null,
      }),
    );
    expect(filtered).toContain(esc(t.list.emptyFilteredTitle));
    const gone = draw(locale, props({ chosen: OLD, detail: null, detailProblem: "gone" }));
    expect(gone).toContain(esc(t.detail.gone));
    expect(gone).toContain(`>${esc(t.title)}</h1>`);
    const broken = draw(locale, props({ detail: null, detailProblem: "error" }));
    expect(broken).toContain(esc(t.detail.error));
    expect(broken).toMatch(/role="alert"/);
  });

  it("answers of the forms: each refusal and failure has its own words, and the box keeps what was typed", () => {
    for (const code of ["not_paused", "window_closed"] as const) {
      const out = draw(locale, props(), { status: "refused", code });
      expect(out).toContain(esc(t.refusal[CHAT_REFUSAL_OF[code]]));
    }
    expect(draw(locale, props(), { status: "invalid" })).toContain(
      esc(t.refusal.invalid.split("{max}")[0]!),
    );
    expect(draw(locale, props(), { status: "unavailable" })).toContain(
      esc(t.refusal.replyUnavailable),
    );
    expect(draw(locale, props(), { status: "sent" })).toContain(esc(t.reply.sent));
    // The same words for the two other forms.
    const takeOver = draw(locale, props({ detail: detail({ paused: false, handoffs: [] }) }), {
      status: "refused",
      code: "chat_over",
    });
    expect(takeOver).toContain(esc(t.refusal.chatOver));
    const resumeFailed = draw(locale, props(), { status: "unavailable" });
    expect(resumeFailed).toContain(esc(t.refusal.unavailable));
  });

  it("announces what changes (review M7, UX): the banner is a status region that is always in the page, so is each delivery status, and the stalled hint", () => {
    const region = /<div[^>]*data-slot="chat-banner"[^>]*>/;
    for (const given of [
      props(),
      props({ detail: detail({ paused: false, resumed: true, live: false }) }),
      props({ detail: detail({ paused: false, live: true, handoffs: [] }) }), // no banner: the region is still there
    ]) {
      const out = draw(locale, given);
      expect(out).toMatch(region);
      expect(out.match(region)![0]).toContain('role="status"');
      expect(out.match(region)![0]).toContain('tabindex="-1"');
    }
    const quiet = draw(locale, props({ detail: detail({ paused: false, handoffs: [] }) }));
    expect(quiet).not.toContain("data-banner=");
    const replied = draw(locale, props({ detail: detail({ staff_replies: [staff("sent")] }) }));
    expect(replied).toMatch(/<p[^>]*role="status"[^>]*>\s*<span[^>]*data-delivery="sent"/);
    // The hint that the status no longer moves is drawn by the screen's state, not by the page: not at first.
    expect(
      draw(locale, props({ detail: detail({ staff_replies: [staff("queued")] }) })),
    ).not.toContain(esc(t.detail.stalled));
  });

  it("ties a refusal to the box (review UX): described by the hint and the error, and invalid only while there is one", () => {
    const calm = draw(locale, props());
    const box = calm.match(/<textarea[^>]*>/)![0];
    expect(box).toMatch(/aria-describedby="[^" ]+-hint [^" ]+-error"/);
    expect(box).not.toContain(' aria-invalid="');
    const refused = draw(locale, props(), { status: "invalid" });
    const refusedBox = refused.match(/<textarea[^>]*>/)![0];
    expect(refusedBox).toContain('aria-invalid="true"');
    const errorId = /aria-describedby="[^" ]+ ([^"]+-error)"/.exec(refusedBox)![1]!;
    expect(refused).toContain(`id="${errorId}"`);
  });

  it("is laid out as three panels from 1360 px, list and chat from lg, one column on a phone, with no physical sides (T325)", () => {
    const out = draw(locale, props());
    const grid = /<div data-workspace="true" class="([^"]*)"/.exec(out);
    expect(grid).not.toBeNull();
    const classes = grid![1]!.split(" ");
    expect(classes).toContain("grid");
    expect(classes).toContain("lg:grid-cols-[minmax(16rem,20rem)_minmax(0,1fr)]");
    expect(classes).toContain(
      "min-[85rem]:grid-cols-[minmax(16rem,20rem)_minmax(16rem,18rem)_minmax(0,1fr)]",
    );
    expect(classes).not.toContain("grid-cols-2");
    // In reading order (the start side first): the list, the details, the chat. The chat takes the rest (1fr).
    const order = [...out.matchAll(/data-panel="(\w+)"/g)].map((m) => m[1]);
    expect(order).toEqual(["list", "details", "chat"]);
    // The details panel stands in the row only from 1360 px; below, the chat's header opens it in a dialog.
    const details =
      /<section aria-labelledby="conversation-details" data-panel="details" class="([^"]*)"/.exec(
        out,
      );
    expect(details![1]!.split(" ")).toEqual(expect.arrayContaining(["hidden", "min-[85rem]:flex"]));
    expect(out).toContain(`aria-haspopup="dialog"`);
    expect(out).toMatch(/class="[^"]*min-\[85rem\]:hidden[^"]*"[^>]*>.*?/);
    const chat =
      /<section tabindex="-1" aria-label="([^"]*)" data-panel="chat" class="([^"]*)"/.exec(out);
    expect(chat![1]).toBe(esc(t.detail.label));
    expect(chat![2]).toContain("min-w-0");
    expect(out).not.toMatch(/class="[^"]*\b(?:ml|mr|pl|pr|left|right|text-left|text-right)-/);
    // A customer's words and numbers are isolated, so they read right in a right-to-left line.
    expect(out).toContain('dir="auto"');
    expect(out).toContain('<bdi dir="ltr"');
  });

  it("the composer is one box across the chat with its send button, and nothing else: no attachment, no pause or resume under it (T325)", () => {
    const out = draw(locale, props());
    const reply = /<form [^>]*data-conversation-reply[^>]*>([\s\S]*?)<\/form>/.exec(out);
    expect(reply).not.toBeNull();
    const box = reply![1]!;
    expect(box).toMatch(/<textarea[^>]*class="[^"]*flex-1[^"]*"/);
    expect(box.match(/<button/g)).toHaveLength(1);
    expect(box).toContain(esc(t.reply.send));
    expect(box).not.toContain(esc(t.resume.button));
    expect(box).not.toContain(esc(t.takeOver.button));
    expect(out).not.toContain('type="file"');
    // The 4,096 limit and the placeholder.
    expect(box).toContain(`maxLength="4096"`);
    expect(box).toContain(`placeholder="${esc(t.reply.placeholder)}"`);
  });

  it("exactly one control in the chat's header: give it back when paused, take over when it may be, none for a viewer or an ended chat (T325)", () => {
    const header = (out: string) => /<header[^>]*>([\s\S]*?)<\/header>/.exec(out)![1]!;
    const forms = (out: string) => (out.match(/<form /g) ?? []).length;

    const paused = draw(locale, props());
    expect(header(paused)).toContain("data-conversation-resume");
    expect(header(paused)).not.toContain("data-conversation-takeover");
    expect(paused.match(/data-conversation-resume/g)).toHaveLength(1);
    // The header's control, the composer and (T321) the question of "חסימת איש קשר" in the details, which is in the page
    // from the start (a closed dialog) and is the only form of it.
    expect(forms(paused)).toBe(3);

    const closed = draw(
      locale,
      props({ detail: detail({ window_open: false, window_closes_at: null }) }),
    );
    expect(header(closed)).toContain("data-conversation-resume");
    expect(forms(closed)).toBe(2);

    const active = draw(
      locale,
      props({ detail: detail({ paused: false, outcome: "answered", handoffs: [] }) }),
    );
    expect(header(active)).toContain("data-conversation-takeover");
    expect(active.match(/data-conversation-takeover/g)).toHaveLength(1);
    expect(forms(active)).toBe(2);
    expect(active).toContain(esc(t.reply.takeOverFirst));

    const viewer = draw(locale, props({ manage: false }));
    expect(forms(viewer)).toBe(0);
    expect(viewer).not.toContain(esc(t.reply.takeOverFirst));

    const over = draw(
      locale,
      props({ detail: detail({ paused: false, live: false, outcome: "answered", handoffs: [] }) }),
    );
    expect(forms(over)).toBe(1); // only the block question of the details
  });

  it("the details panel: what needs you and why, the next step, and the folds from the chat's own data (T325)", () => {
    const out = draw(
      locale,
      props({
        page: page([row({ counts: { ...COUNTS, chats: 2, bookings: 1 } })]),
        detail: detail({
          bookings: [
            {
              id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
              conversation_id: CHAT,
              customer_name: "דנה לוי",
              service_name: "צבע",
              starts_at: "2026-12-20T08:00:00Z",
              ends_at: "2026-12-20T09:00:00Z",
              created_at: "2026-12-17T10:02:00Z",
            },
          ],
          leads: [
            {
              id: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
              customer_name: "דנה לוי",
              phone: "050-0000000",
              phone_last4: "0000",
              service_name: "תספורת",
              note: "רוצה לשמוע מחיר",
              created_at: "2026-12-17T10:02:30Z",
            },
          ],
        }),
      }),
    );
    const panel =
      /<section aria-labelledby="conversation-details"[\s\S]*?<\/section><section tabindex/.exec(
        out,
      )![0];
    expect(panel).toContain(
      `<h2 id="conversation-details" class="text-h3">${esc(t.details.title)}</h2>`,
    );
    // Paused: what needs you, the reason and her summary, and the next step for an owner.
    expect(panel).toContain("data-details-intervention");
    expect(panel).toContain(esc(t.details.interventionTitle));
    expect(panel).toContain(esc(t.outcomeCard.reason.customer_requested));
    expect(panel).toContain("בקשה לדבר עם אדם");
    expect(panel).toContain(`data-next-step="answerThenResume"`);
    expect(panel).toContain(esc(t.details.next.answerThenResume));
    // The folds, each a native details with a heading in its summary; the handoffs open while she is paused.
    for (const name of ["customer", "activity", "bookings", "context", "handoffs"]) {
      expect(panel).toContain(`data-details-section="${name}"`);
    }
    expect(panel).toMatch(/<details[^>]*data-details-section="handoffs" open=""/);
    expect(panel).not.toMatch(/<details[^>]*data-details-section="bookings" open=""/);
    // Only what the data holds: the name she gave once, the services named, the row's counts, the version.
    expect(panel.match(/דנה לוי/g)!.length).toBeGreaterThanOrEqual(1);
    expect(panel).toContain("צבע, תספורת");
    expect(panel).toContain(locale === "he" ? "2 שיחות" : "2 chats");
    expect(panel).toContain(esc(t.outcomeCard.versionValue.replace("{version}", "12")));
    // A chat the owner took over is not "handed over by her": T309's words for a paused chat.
    const taken = draw(
      locale,
      props({
        detail: detail({
          handoffs: [
            {
              id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
              reason: "owner_took_over",
              summary: "השתלטות",
              created_at: "2026-12-17T10:01:00Z",
            },
          ],
        }),
      }),
    );
    expect(taken).toContain(esc(t.banner.pausedText));
    expect(taken).not.toContain(esc(t.details.interventionText));
    // A viewer is told the chat waits for the team, not what to press.
    const viewer = draw(locale, props({ manage: false }));
    expect(viewer).toContain(`data-next-step="waitingForTeam"`);
    // Not paused: no intervention, the outcome and that she answers.
    const active = draw(
      locale,
      props({ detail: detail({ paused: false, outcome: "answered", handoffs: [] }) }),
    );
    expect(active).not.toContain("data-details-intervention");
    expect(active).toContain(esc(t.details.receptionistActive));
    expect(active).toContain(`data-next-step="canTakeOver"`);
  });

  it("an answered chat that is still paused says so, not that it waits, in the row, the header and the details (T360)", () => {
    const answered = props({
      page: page([row({ outcome: "staff_answered" })]),
      detail: detail({ outcome: "staff_answered" }),
    });
    const out = draw(locale, answered);
    const word = esc(t.outcome.staff_answered);
    const rowLink = /<a [^>]*data-paused="true"[^>]*>([\s\S]*?)<\/a>/.exec(out)![0];
    const header = (markup: string) => /<header[^>]*>([\s\S]*?)<\/header>/.exec(markup)![1]!;
    expect(rowLink).toContain(word);
    expect(rowLink).not.toContain(esc(t.list.waitingBadge));
    expect(rowLink).not.toContain("border-warning");
    expect(header(out)).toContain('data-chat-status="staff_answered"');
    expect(header(out)).toContain(word);
    expect(header(out)).not.toContain(esc(t.list.waitingBadge));
    const panel =
      /<section aria-labelledby="conversation-details"[\s\S]*?<\/section><section tabindex/.exec(
        out,
      )![0];
    expect(panel).toContain("data-details-answered");
    expect(panel).toContain(word);
    expect(panel).not.toContain("data-details-intervention");
    expect(panel).not.toContain(esc(t.details.interventionTitle));
    expect(panel).toContain(`data-next-step="answered"`);
    // She is still paused: the banner says it and the chat can be given back.
    expect(out).toContain(`data-banner="paused"`);
    expect(out).toContain("data-conversation-resume");
    expect(draw(locale, { ...answered, manage: false })).toContain(
      esc(t.details.next.answeredViewer),
    );
  });

  it("says in one line that what it shows is not current, and only then (T360)", () => {
    expect(draw(locale, props({ stale: "failed" }))).toContain(esc(t.notCurrent));
    expect(draw(locale, props())).not.toContain(esc(t.notCurrent));
    // After a 401 nothing will be drawn again: it says to sign in, with a plain link to this same view.
    const ended = draw(locale, props({ stale: "signedOut" }));
    expect(ended).toContain(esc(t.signedOut));
    expect(ended).not.toContain(esc(t.notCurrent));
    expect(ended).toMatch(
      new RegExp(
        `<a href="${prefix(locale)}/businesses/${ID}/conversations\\?chat=${CHAT}"[^>]*>${esc(t.signInAgain)}</a>`,
      ),
    );
  });

  it("the list has a search over its page, its heading is the page's, and no green anywhere (T325)", () => {
    const out = draw(locale, props());
    expect(out).toContain(`<h1 id="conversations-list" class="text-h2">${esc(t.title)}</h1>`);
    expect(out).toContain('role="search"');
    expect(out).toContain(`placeholder="${esc(t.list.searchPlaceholder)}"`);
    expect(out).toContain(`>${esc(t.list.search)}</label>`);
    expect(out).not.toMatch(/\b(?:bg|text|border)-success\b/);
    const booked = draw(
      locale,
      props({
        page: page([row({ paused: false, outcome: "booked" })]),
        detail: detail({ paused: false, outcome: "booked" }),
      }),
    );
    expect(booked).not.toMatch(/data-tone="success"|\bsuccess\b/);
  });

  it("holds no string of its own: every word is the catalogue's or the data's", () => {
    const out = draw(locale, props({ detail: detail({ staff_replies: [staff("sent")] }) }));
    const words = wordsOf(out);
    if (locale === "en") {
      // English words only, but for what the customers and the team wrote (the Hebrew data).
      const own = words.replaceAll(/[֐-׿][֐-׿\s".,?!:'-]*/g, " ").match(/[A-Za-z]{3,}/g);
      expect(own?.length).toBeGreaterThan(0);
      for (const word of own ?? []) {
        const known = JSON.stringify(catalogues.en).toLowerCase();
        expect(known, word).toContain(word.toLowerCase());
      }
    } else {
      // No Latin word on the Hebrew page at all.
      expect(words.match(/[A-Za-z]{2,}/g) ?? []).toEqual([]);
    }
  });
});

describe.each(LOCALES)("שיחות on a phone in %s (T362)", (locale) => {
  const t = catalogues[locale].Conversations;
  const classesOf = (out: string, panel: "list" | "chat") =>
    new RegExp(`data-panel="${panel}"(?: data-empty="true")? class="([^"]*)"`)
      .exec(out)![1]!
      .split(" ");
  const bar = (out: string) => /<div data-chat-bar="true"[^>]*>([\s\S]*?)<\/div>/.exec(out)?.[1];

  it("shows the list or the chat, never both, and says it in the markup (no script decides)", () => {
    const none = draw(locale, props({ chosen: null, detail: null }));
    expect(classesOf(none, "list")).not.toContain("max-lg:hidden");
    expect(classesOf(none, "chat")).toContain("hidden");
    expect(bar(none)).toBeUndefined();
    for (const shown of [
      props(),
      props({ chosen: OLD, detail: null, detailProblem: "gone" }),
      props({ detail: null, detailProblem: "error" }),
    ]) {
      const out = draw(locale, shown);
      // Hidden on a phone and still in the page, so the search and the drafts live on.
      expect(classesOf(out, "list")).toContain("max-lg:hidden");
      expect(classesOf(out, "chat")).not.toContain("hidden");
      // Not a scroll container on a phone, or nothing in it could stick.
      expect(classesOf(out, "chat")).toEqual(
        expect.arrayContaining(["overflow-clip", "lg:overflow-hidden"]),
      );
      expect(classesOf(out, "chat")).not.toContain("overflow-hidden");
    }
  });

  it("the chat starts with a bar back to the same list, naming who the chat is with", () => {
    const out = draw(locale, props({ query: { filter: "paused", cursor: "abc_-123" } }));
    const chat = out.slice(out.indexOf('data-panel="chat"'));
    expect(chat.indexOf("data-chat-bar")).toBeLessThan(chat.indexOf("<header"));
    expect(
      /<div data-chat-bar="true" data-stuck="true" class="([^"]*)"/.exec(out)![1]!.split(" "),
    ).toEqual(expect.arrayContaining(["sticky", "z-sticky", "lg:hidden"]));
    expect(bar(out)).toContain(
      `href="${prefix(locale)}/businesses/${ID}/conversations?filter=paused&amp;cursor=abc_-123"`,
    );
    expect(bar(out)).toContain(esc(t.detail.back));
    expect(bar(out)).toMatch(/<a [^>]*class="[^"]*min-h-11/);
    // The heading says who it is; the bar says it again for the eye only.
    expect(bar(out)).toMatch(
      /<span aria-hidden="true"[^>]*><span[^>]*><span[^>]*><bdi[^>]*>•••-2231<\/bdi>/,
    );
  });

  it("a chat that is gone or cannot be read has the way back, and names no one", () => {
    for (const problem of ["gone", "error"] as const) {
      const out = draw(locale, props({ chosen: OLD, detail: null, detailProblem: problem }));
      expect(out).toContain(esc(t.detail[problem]));
      expect(bar(out)).toContain(`href="${prefix(locale)}/businesses/${ID}/conversations"`);
      expect(bar(out)).not.toContain('aria-hidden="true" class="px-2');
    }
  });

  it("the box stays in reach and is short: the hint for a screen reader, the counter only near the limit", () => {
    const out = draw(locale, props());
    const form = /<form [^>]*data-conversation-reply[^>]*>[\s\S]*?<\/form>/.exec(out)![0];
    expect(/<form [^>]*class="([^"]*)"/.exec(form)![1]!.split(" ")).toEqual(
      expect.arrayContaining(["max-lg:sticky", "max-lg:bottom-0", "max-lg:z-sticky", "bg-card"]),
    );
    expect(form).toMatch(/data-slot="field-hint" class="[^"]*max-lg:sr-only/);
    expect(form).toMatch(/class="[^"]*max-lg:hidden[^"]*"[^>]*><bdi>/);
  });

  it("says no model cost, on the rows or in the details (not even in a waiting row's empty line)", () => {
    const quiet = { ...COUNTS, handoffs: 0 };
    const out = draw(locale, props({ page: page([row({ counts: quiet })]) }));
    expect(out).not.toMatch(/דולר|USD|0\.0123/);
    // A waiting row with nothing to count ends at her message.
    const link = /<a [^>]*data-paused="true"[^>]*>[\s\S]*?<\/a>/.exec(out)![0];
    expect(link).toMatch(/יש מישהו שיכול לענות לי\?<\/span><\/a>$/);
    expect(out).toContain('data-details-section="activity"');
    expect(out).not.toContain('data-details-section="cost"');
    // When the chat started is under "activity" now.
    const activity = out.slice(out.indexOf('data-details-section="activity"'));
    expect(activity.slice(0, activity.indexOf("</details>"))).toContain(esc(t.details.started));
  });
});

// ---- T367: the name, and the search over every customer ---------------------------------------------------------------

describe.each(LOCALES)("the name and the search on שיחות in %s (T367)", (locale) => {
  const t = catalogues[locale].Conversations;
  const named = () =>
    props({
      page: page([row({ customer_name: "<b>דנה</b> בדיקה" })]),
      detail: detail({ customer_name: "<b>דנה</b> בדיקה" }),
    });

  it("shows the newest name beside the masked number in the row, the chat's header and the phone's bar, cut before the number", () => {
    const out = draw(locale, named());
    const name = esc("<b>דנה</b> בדיקה");
    const shown = new RegExp(
      `data-customer-name="true" class="min-w-0 truncate[^"]*">${name}</span><span class="shrink-0[^"]*"><bdi[^>]*>•••-2231`,
      "g",
    );
    expect(out.match(shown)).toHaveLength(3);
    expect(out).not.toContain("<b>");
    // No name given: the masked number alone.
    expect(draw(locale, props())).not.toContain("data-customer-name");
  });

  it("has the search box whenever the business has customers, whatever this page holds, and none for a business with none", () => {
    const empty = (totals: Record<string, number>) =>
      draw(
        locale,
        props({
          page: page([], {
            totals: { contacts: 0, waiting: 0, unanswered: 0, blocked: 0, ...totals },
          }),
          chosen: null,
          detail: null,
        }),
      );
    expect(empty({ contacts: 30 })).toContain('role="search"');
    expect(empty({ blocked: 1 })).toContain('role="search"');
    expect(empty({})).not.toContain('role="search"');
  });

  const status = (
    found: Found | null,
    filter: "all" | "paused" = "all",
    blocked = 0,
    lastFourOnly = false,
  ) =>
    html(
      locale,
      <SearchStatus
        businessId={ID}
        found={found}
        filter={filter}
        blocked={blocked}
        lastFourOnly={lastFourOnly}
      />,
    );
  const found = (over: Partial<Found> = {}): Found => ({
    status: "found",
    rows: [],
    next: null,
    more: "idle",
    ...over,
  });

  it("tells who may search the last four digits only that a longer number finds nobody", () => {
    const hint = esc(t.list.searchLastFour);
    expect(status(found(), "all", 0, true)).toContain(hint);
    // Words can still match the digits: the line stands beside the count too.
    expect(status(found({ rows: [row()] }), "paused", 0, true)).toContain(hint);
    expect(status(found({ status: "searching" }), "all", 0, true)).not.toContain(hint);
    expect(status(found())).not.toContain(hint);
  });

  it("says in one status region what the search came to: how many, nothing (naming the tab), blocked ones, or that it could not", () => {
    expect(status(null)).toMatch(/^<div role="status"[^>]*><\/div>$/);
    expect(status(found({ status: "searching" }))).toContain(esc(t.list.searching));
    expect(status(found({ rows: [row(), row({ contact_id: "x" })] }))).toContain(
      locale === "he" ? "נמצאו 2 לקוחות" : "2 customers found",
    );
    expect(status(found({ rows: [row()], next: "c" }))).toContain(
      esc(locale === "he" ? "מוצג לקוח אחד, ויש עוד" : "One customer shown, and there are more"),
    );
    expect(status(found())).toContain(esc(t.list.searchEmpty));
    expect(status(found())).not.toContain(esc(t.list.searchBlockedHint));
    expect(status(found(), "all", 2)).toContain(esc(t.list.searchBlockedHint));
    const waiting = status(found(), "paused", 2);
    expect(waiting).toContain(esc(t.list.searchEmptyIn.replace("{tab}", t.list.paused)));
    expect(waiting).not.toContain(esc(t.list.searchBlockedHint));
    expect(status(found({ status: "failed" }))).toContain(esc(t.list.searchFailed));
    const ended = status(found({ status: "signedOut" }));
    expect(ended).toContain(esc(t.signedOut));
    expect(ended).toContain(`href="${prefix(locale)}/businesses/${ID}/conversations"`);
    expect(status(found({ rows: [row()], more: "failed" }))).toContain(
      esc(t.list.searchMoreFailed),
    );
  });
});

describe.each(LOCALES)("the full number on שיחות in %s (T367)", (locale) => {
  const t = catalogues[locale].Conversations;
  const header = (out: string) => /<header[^>]*>([\s\S]*?)<\/header>/.exec(out)![1]!;
  const show = `>${esc(t.phone.show)}</button>`;

  it("offers an owner or an administrator the button in the chat's header and in the details, and others none", () => {
    const out = draw(locale, props());
    expect(header(out)).toContain(show);
    // The header, the details panel and (closed) nothing else: the dialog draws its own only when open.
    expect(out.split(show)).toHaveLength(3);
    expect(out).not.toContain("tel:");
    expect(draw(locale, props({ manage: false }))).not.toContain(esc(t.phone.show));
    const none = draw(locale, props({ detail: detail({ phone_last4: null }) }));
    expect(none).not.toContain(esc(t.phone.show));
    expect(none).toContain(esc(t.list.noNumber));
  });

  const number = (reveal: Reveal) =>
    html(locale, <CustomerNumber number={{ reveal, ask: vi.fn() }} />);

  it("becomes a link that calls her, and says when it could not", () => {
    const shown = number({ status: "shown", phone: "+972500000123" });
    expect(shown).toMatch(
      /<a href="tel:\+972500000123"[^>]*><bdi dir="ltr">\+972 50-000-0123<\/bdi>/,
    );
    expect(shown).not.toContain(show);
    // As tall as the buttons beside it at every width, not the diary's inline link from 768 px.
    expect(shown).toMatch(/<a href="tel:[^"]*" class="[^"]*\bmin-h-11\b[^"]*\bmd:min-h-11\b/);
    expect(shown).not.toContain("md:min-h-0");
    expect(number({ status: "asking" })).toMatch(/<button [^>]*aria-disabled="true"/);
    const failed = number({ status: "failed" });
    expect(failed).toContain(show);
    expect(failed).toMatch(new RegExp(`<div role="status"[^>]*>${esc(t.phone.failed)}</div>`));
    expect(number({ status: "forbidden" })).toContain(esc(t.phone.forbidden));
    const none = number({ status: "no_phone" });
    expect(none).not.toContain(show);
    expect(none).toContain(esc(t.list.noNumber));
    // The live region is there before anything is said in it.
    expect(number({ status: "hidden" })).toMatch(/<div role="status"[^>]*><\/div>/);
  });

  it("calls a number she left only where the API sent it whole, else shows its last four", () => {
    const left = (phone: string | null) => ({
      id: "m1",
      customer_name: "דנה",
      phone,
      phone_last4: "0456",
      message: "תחזרו אליי",
      created_at: "2026-12-17T10:02:00Z",
    });
    const drawn = (phone: string | null) =>
      draw(
        locale,
        props({
          detail: detail({
            messages_taken: [left(phone)],
            leads: [{ ...left(phone), id: "l1", service_name: null, note: "" }],
          }),
        }),
      );
    // Twice each: the message and the lead, in the details panel.
    expect(drawn("+972500000456").match(/<a href="tel:\+972500000456"/g)).toHaveLength(2);
    const masked = drawn(null);
    expect(masked).not.toContain("tel:");
    expect(masked.match(/•••-0456/g)).toHaveLength(2);
  });
});

// ---- T321: blocking a contact ----------------------------------------------------------------------------------------

describe.each(LOCALES)("blocking a contact on שיחות in %s (T321)", (locale) => {
  const t = catalogues[locale].Conversations;
  const b = t.block;
  const header = (out: string) => /<header[^>]*>([\s\S]*?)<\/header>/.exec(out)![1]!;
  const detailsPanel = (out: string) =>
    /<section aria-labelledby="conversation-details"[\s\S]*?<\/section><section tabindex/.exec(
      out,
    )![0];
  const free = () =>
    props({ detail: detail({ paused: false, outcome: "answered", handoffs: [] }) });

  it("an owner of a contact who is not blocked has the button in the customer fold and the question with its reasons, none chosen first", () => {
    const out = draw(locale, free());
    const panel = detailsPanel(out);
    const customer = /<details[^>]*data-details-section="customer"[\s\S]*?<\/details>/.exec(
      panel,
    )![0];
    expect(customer).toContain(`data-block-control="open"`);
    expect(customer).toContain(`aria-haspopup="dialog"`);
    expect(customer).toContain(`>${esc(b.button)}</button>`);
    // The question: its title and what it does, the optional reason as a group of five, "no reason" chosen, two buttons.
    expect(customer).toContain(`>${esc(b.dialogTitle)}</h2>`);
    expect(customer).toContain(esc(b.dialogText));
    expect(customer).toContain(
      `<legend class="mb-1 text-sm font-medium">${esc(b.reasonLegend)}</legend>`,
    );
    const radios = [...customer.matchAll(/<input type="radio"[^>]*>/g)].map((m) => m[0]);
    expect(radios).toHaveLength(5);
    expect(radios.map((r) => /value="([^"]*)"/.exec(r)![1])).toEqual([
      "spam",
      "abuse",
      "not_a_customer",
      "other",
      "",
    ]);
    expect(radios.filter((r) => r.includes("checked"))).toHaveLength(1);
    expect(radios[4]).toContain("checked");
    expect(radios.every((r) => r.includes('name="reason"'))).toBe(true);
    for (const word of [
      b.reasons.spam,
      b.reasons.abuse,
      b.reasons.not_a_customer,
      b.reasons.other,
      b.reasons.none,
    ]) {
      expect(customer).toContain(esc(word));
    }
    expect(customer).toContain(`>${esc(b.cancel)}</button>`);
    expect(customer).toContain(esc(b.confirm));
    expect(customer).not.toContain(esc(b.unblock));
    // The reason is a fixed list: no field to type in.
    expect(customer).not.toMatch(/<(textarea|input type="text")/);
  });

  it("a viewer and an operator see no block control, no history of it to press, and none of its words as a control", () => {
    for (const given of [free(), props({ detail: blockedDetail() })]) {
      const out = draw(locale, { ...given, manage: false });
      expect(out).not.toContain("data-block-control");
      expect(out).not.toContain("<form");
      expect(out).not.toContain(esc(b.button));
      expect(out).not.toContain(esc(b.dialogTitle));
      expect(out).not.toContain(esc(b.unblock));
    }
  });

  it("a blocked chat: the badge, the notice with the way to unblock in place of the box, no take-over, no pause said, and the unblock button in an open customer fold", () => {
    const out = draw(locale, props({ detail: blockedDetail() }));
    expect(header(out)).toContain(`data-chat-blocked`);
    expect(header(out)).toContain(esc(b.badge));
    expect(out).not.toContain("data-conversation-reply");
    expect(out).not.toContain("<textarea");
    expect(out).not.toContain("data-conversation-takeover");
    // U2: the notice says why and has "ביטול חסימה" in it, tied to the line by aria-describedby.
    const notice = /<div[^>]*data-conversation-blocked-notice[^>]*>[\s\S]*?<\/form><\/div>/.exec(
      out,
    )![0];
    expect(notice).toContain(esc(t.refusal.contactBlocked));
    expect(notice).toContain(esc(b.unblock));
    expect(notice).toContain(`action="UNBLOCK"`);
    expect(notice).toMatch(/aria-describedby="[^" ]+-text [^" ]+-error"/);
    // U1: a chat that was paused and is now blocked says one thing. No "waiting for you" in the header, no amber banner,
    // no pause intervention in the details, no "next step", and no way back to the receptionist until the block is lifted.
    expect(header(out)).not.toContain(esc(t.list.waitingBadge));
    expect(header(out)).not.toContain("data-chat-status");
    expect(header(out)).not.toContain("data-conversation-resume");
    expect(out).not.toContain(`data-banner="paused"`);
    expect(out).not.toContain(esc(t.banner.pausedTitle));
    expect(out).not.toContain(esc(t.banner.windowOpen.split("{time}")[0]!));
    const panel = detailsPanel(out);
    expect(panel).toContain("data-details-blocked");
    expect(panel).toContain(esc(b.active));
    expect(panel).not.toContain(esc(t.refusal.contactBlocked));
    expect(panel).not.toContain("data-details-intervention");
    expect(panel).not.toContain("data-next-step");
    expect(panel).toMatch(/<details[^>]*data-details-section="customer" open=""/);
    expect(panel).toContain(`data-block-control="blocked"`);
    expect(panel).toContain(`>${esc(b.unblock)}</span>`);
    expect(panel).not.toContain(`>${esc(b.button)}</button>`);
    // A blocked contact who is not paused has the notice too and no take-over.
    const quiet = draw(locale, props({ detail: blockedDetail({ paused: false, handoffs: [] }) }));
    expect(quiet).toContain("data-conversation-blocked-notice");
    expect(quiet).not.toContain("data-conversation-takeover");
    expect(quiet).not.toContain("data-conversation-resume");
    // Lifted, the same chat says its pause again, with the way back and the banner (nothing was lost).
    const lifted = draw(
      locale,
      props({
        detail: detail({
          block_history: [
            period(3, { unblocked_at: "2026-12-14T09:00:00Z", unblocked_by_you: true }),
          ],
        }),
      }),
    );
    expect(lifted).toContain(`data-banner="paused"`);
    expect(lifted).toContain("data-conversation-resume");
    expect(lifted).not.toContain("data-conversation-blocked-notice");
  });

  it("a viewer of a blocked chat reads the badge and that the block is active, and is not told to unblock (U2)", () => {
    const out = draw(locale, { ...props({ detail: blockedDetail() }), manage: false });
    expect(out).toContain("data-chat-blocked");
    expect(out).not.toContain("data-conversation-blocked-notice");
    expect(out).not.toContain(esc(t.refusal.contactBlocked));
    expect(detailsPanel(out)).toContain(esc(b.active));
    expect(out).not.toContain(`data-banner="paused"`);
  });

  it("what she sent while blocked is in the timeline of her newest chat only, and in the fold whichever chat is open (R2)", () => {
    const older = draw(locale, props({ detail: blockedDetail({ newest_chat: false }) }));
    expect(older).not.toContain(`data-entry="held"`);
    expect(detailsPanel(older)).toContain(`data-details-section="held"`);
    expect(detailsPanel(older)).toContain("הודעה בזמן חסימה 1");
  });

  it("what she sent while blocked is in the timeline, marked as not answered, and a voice note is said in words", () => {
    const out = draw(locale, props({ detail: blockedDetail() }));
    expect(out.match(/data-entry="held"/g)).toHaveLength(2);
    expect(out.match(new RegExp(esc(b.heldMark), "g"))!.length).toBe(2);
    expect(out).toContain("הודעה בזמן חסימה 1");
    // The voice note has no text: the kind's words, as in the list.
    const second = /<li[^>]*data-entry="held"[\s\S]*?<\/li>/g;
    const items = out.match(second)!;
    expect(items[1]).toContain(esc(t.kind.audio));
    // By time: after her turns of 10:0x, in the order she wrote them.
    expect(out.indexOf(items[0]!)).toBeGreaterThan(out.indexOf("העברתי לצוות"));
    // The same messages are listed in the details with their title.
    const panel = detailsPanel(out);
    expect(panel).toContain(`data-details-section="held"`);
    expect(panel).toContain(esc(b.heldTitle));
    expect(panel).toContain("הודעה בזמן חסימה 1");
    expect(panel).toContain(esc(t.kind.audio));
    // A viewer reads them too.
    const viewer = draw(locale, { ...props({ detail: blockedDetail() }), manage: false });
    expect(viewer.match(/data-entry="held"/g)).toHaveLength(2);
    expect(viewer).toContain(esc(b.badge));
    // Nothing held: no held line and no fold.
    const none = draw(locale, free());
    expect(none).not.toContain(`data-entry="held"`);
    expect(none).not.toContain(`data-details-section="held"`);
  });

  it("the block history: each period with when, by whom and why, the open one marked active, no names and no fold when there is none", () => {
    const closed = period(3, {
      reason: null,
      unblocked_at: "2026-12-14T09:00:00Z",
      unblocked_by_you: false,
      blocked_by_you: false,
    });
    const open = period(7, { reason: "abuse" });
    const out = draw(
      locale,
      props({ detail: blockedDetail({ block: open, block_history: [open, closed] }) }),
    );
    const fold = /<details[^>]*data-details-section="blocks"[\s\S]*?<\/details>/.exec(out)![0];
    expect(fold).toContain(esc(b.historyTitle));
    // The digest of an open block: active. Two periods, the newest first.
    expect(fold).toContain(esc(b.active));
    expect(fold.match(/data-block-period/g)).toHaveLength(2);
    expect(fold).toContain(esc(b.reasons.abuse));
    expect(fold).toContain(esc(b.you));
    // The closed period was done by another user and lifted by one, without a reason said.
    expect(fold).toContain(esc(b.other));
    expect(fold).not.toContain(esc(b.reasons.spam));
    expect(fold).toContain(esc(b.historyUnblocked.split("{date}")[0]!));
    // Lifted: the digest says when and by whom, not "active"; the fold is there with the history, the button is back.
    const lifted = draw(
      locale,
      props({
        detail: detail({
          paused: false,
          handoffs: [],
          block_history: [
            period(3, { unblocked_at: "2026-12-14T09:00:00Z", unblocked_by_you: true }),
          ],
        }),
      }),
    );
    expect(lifted).toMatch(/data-details-section="blocks"/);
    expect(lifted).not.toContain(esc(b.active));
    expect(lifted).toContain(`data-block-control="open"`);
    expect(lifted).not.toContain("data-chat-blocked");
    // Never blocked: no fold.
    expect(draw(locale, free())).not.toContain(`data-details-section="blocks"`);
  });

  it("the list: a fourth tab with its count, a blocked row badged and not marked as waiting, and the empty state of the filter", () => {
    const tabs = (out: string) =>
      [...out.matchAll(/conversations\?filter=(\w+)"/g)].map((m) => m[1]);
    const out = draw(
      locale,
      props({
        page: page([row()], { totals: { contacts: 4, waiting: 1, unanswered: 2, blocked: 3 } }),
      }),
    );
    expect(tabs(out)).toEqual(["paused", "unanswered", "blocked"]);
    expect(out).toMatch(
      new RegExp(`filter=blocked"[^>]*>${esc(t.list.blocked)} <bdi[^>]*>3</bdi>`),
    );
    const onTab = draw(
      locale,
      props({
        query: { filter: "blocked", cursor: null },
        page: page([row({ blocked: true })], {
          totals: { contacts: 0, waiting: 0, unanswered: 0, blocked: 1 },
        }),
        detail: blockedDetail(),
      }),
    );
    expect(onTab).toMatch(
      /<a [^>]*aria-current="page"[^>]*filter=blocked|filter=blocked[^>]*aria-current="page"/,
    );
    const rowLink = /<a [^>]*data-blocked="true"[^>]*>([\s\S]*?)<\/a>/.exec(onTab)![1]!;
    expect(rowLink).toContain(esc(b.badge));
    expect(rowLink).not.toContain(esc(t.list.waitingBadge));
    expect(rowLink).toContain("•••-2231");
    // Everyone who wrote is blocked: the empty "הכול" says so and leads to them, and never says nobody wrote.
    const nobodyElse = draw(
      locale,
      props({
        page: page([], { totals: { contacts: 0, waiting: 0, unanswered: 0, blocked: 2 } }),
        chosen: null,
        detail: null,
      }),
    );
    expect(nobodyElse).not.toContain(esc(t.list.emptyTitle));
    expect(nobodyElse).not.toContain(esc(t.list.emptyFilteredTitle));
    // U3: it says that blocked contacts exist and how many, and where they are.
    expect(nobodyElse).toContain(
      esc(
        locale === "he"
          ? t.list.allBlockedTitle.replace(/\{count, plural.*/, "2 אנשי קשר חסומים")
          : "2 contacts are blocked",
      ),
    );
    expect(nobodyElse).toContain(esc(t.list.allBlockedText));
    expect(nobodyElse).toMatch(
      new RegExp(
        `<a [^>]*class="text-primary[^>]*href="[^"]*filter=blocked"[^>]*>${esc(t.list.allBlockedLink)}</a>`,
      ),
    );
    const one = draw(
      locale,
      props({
        page: page([], { totals: { contacts: 0, waiting: 0, unanswered: 0, blocked: 1 } }),
        chosen: null,
        detail: null,
      }),
    );
    expect(one).toContain(locale === "he" ? "איש קשר אחד חסום" : "One contact is blocked");
    // The empty state names the filter, and goes back to everyone.
    const empty = draw(
      locale,
      props({
        page: page([]),
        query: { filter: "blocked", cursor: null },
        chosen: null,
        detail: null,
      }),
    );
    expect(empty).toContain(esc(t.list.emptyBlockedTitle));
    expect(empty).not.toContain(esc(t.list.emptyFilteredTitle));
    expect(empty).toContain(esc(t.list.all));
  });

  it("a reply written before the block and not sent says so, in its own words and the danger tone", () => {
    const out = draw(
      locale,
      props({
        detail: blockedDetail({
          staff_replies: [staff("failed", { delivery_error_code: "contact_blocked_at_send" })],
        }),
      }),
    );
    expect(out).toContain(`data-delivery="contactBlockedAtSend"`);
    expect(out).toContain(`>${esc(t.delivery.contactBlockedAtSend)}</span>`);
    expect(out).toMatch(/data-tone="danger"[^>]*data-delivery="contactBlockedAtSend"/);
  });

  it("the answers of the two forms: the refusal, and the words of a person who may not block", () => {
    const refused = draw(locale, free(), { status: "refused", code: "contact_blocked" });
    expect(refused).toContain(esc(t.refusal.contactBlocked));
    expect(draw(locale, free(), { status: "forbidden" })).toContain(esc(t.refusal.blockForbidden));
    expect(draw(locale, free(), { status: "unavailable" })).toContain(esc(t.refusal.unavailable));
    expect(draw(locale, free(), { status: "error" })).toContain(esc(t.refusal.error));
    // The unblock form says it too.
    expect(draw(locale, props({ detail: blockedDetail() }), { status: "forbidden" })).toContain(
      esc(t.refusal.blockForbidden),
    );
    // U5: closed with a period like its siblings, and tied to what it is about by aria-describedby.
    expect(t.refusal.blockForbidden.endsWith(".")).toBe(true);
    const refusedForm = draw(locale, free(), { status: "forbidden" });
    const described = /<fieldset[^>]*aria-describedby="([^"]+)"/.exec(refusedForm)![1]!;
    expect(refusedForm).toContain(`id="${described}"`);
    expect(refusedForm).toMatch(
      new RegExp(
        `<p [^>]*id="${described}"[^>]*role="alert">(?:<svg.*?</svg>)?${esc(t.refusal.blockForbidden)}</p>`,
      ),
    );
    // Calm: no refusal words in a page that has none to say.
    expect(draw(locale, free())).not.toContain(esc(t.refusal.blockForbidden));
  });

  it("said once it is done: nothing is announced before an answer, and the status line is always in the page", () => {
    const out = draw(locale, free());
    const line = /<p [^>]*role="status"[^>]*tabindex="-1"[^>]*>([^<]*)<\/p>/.exec(
      detailsPanel(out),
    );
    expect(line).not.toBeNull();
    expect(line![1]).toBe("");
    expect(out).not.toContain(esc(b.blockedDone));
    expect(out).not.toContain(esc(b.unblockedDone));
  });
});
