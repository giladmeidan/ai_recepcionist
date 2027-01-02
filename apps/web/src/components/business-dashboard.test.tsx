import { buttonVariants } from "@aibos/ui";
import { createTranslator } from "next-intl";
import { describe, expect, it, vi } from "vitest";
import type { Overview } from "../api/overview";
import type { Gate } from "../api/snapshots";
import type { DashboardData } from "../business/overview-load";
import { catalogues, esc, html, ID, view } from "../test-support/businesses";
import type { OnboardingState } from "../setup/view";
import { BusinessDashboard } from "./business-dashboard";
import { setupProgress } from "./overview-setup";

// T218, T366: what "סקירה" draws from what it is given. The page tests (`[id]/dashboard.test.tsx`) cover the reads and
// which of them fails; the pure rules are `business/overview.test.ts`.

vi.mock("../business/go-live-actions", () => ({
  answerBookingAction: vi.fn(),
  readGoLiveAction: vi.fn(),
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ refresh: vi.fn() }),
}));

describe("setupProgress: the step of the four the session is at, and the one after it", () => {
  it.each([
    ["created", 0, "sources"],
    ["sources", 1, "discovery"],
    ["discovery", 2, "review"],
    ["review", 3, "ready"],
    ["ready", 4, null],
  ] as const)("%s: step %i of 4, next %s", (state, step, next) => {
    expect(setupProgress(state as OnboardingState)).toEqual({ step, total: 4, next });
  });
});

const METRICS = ["customers", "bookings", "handoffs", "unanswered"] as const;

const CHAT = "55555555-5555-4555-8555-555555555555";

const row = (over: object = {}) =>
  ({
    conversation_id: CHAT,
    phone_last4: "4821",
    customer_name: null,
    last_message_at: "2026-12-31T09:48:00Z",
    last_message_kind: "text",
    last_message_preview: "<b>שלום</b>",
    ...over,
  }) as never;

const OVERVIEW: Overview = {
  today_date: "2026-12-31",
  has_chats: true,
  week: {
    customers: 34,
    bookings: 11,
    handoffs: 5,
    unanswered: 4,
    days: [25, 26, 27, 28, 29, 30, 31].map((day, i) => ({
      day: `2026-12-${day}`,
      customers: [4, 2, 8, 6, 7, 9, 5][i]!,
    })),
  },
  previous: { customers: 27, bookings: 8, handoffs: 6, unanswered: 9 },
  today: { items: [], total: 0 },
  tomorrow: 0,
};

const GATES: Gate[] = (
  [
    "document",
    "critical_facts",
    "critical_conflicts",
    "handoff",
    "calendar",
    "whatsapp",
    "simulation",
  ] as const
).map((id) => ({ id, passed: true, items: [], apart: [] }));

const data = (over: Partial<DashboardData> = {}): DashboardData => ({
  now: new Date("2026-12-31T10:00:00Z"),
  published: { version: 12 },
  setup: "ready",
  gates: GATES,
  whatsapp: "connected",
  calendar: "google",
  booking: true,
  waiting: { rows: [], total: 0 },
  suggestions: 0,
  unpublished: false,
  waitlist: false,
  today: { items: [], total: 0, tomorrow: 0 },
  overview: OVERVIEW,
  ...over,
});

describe.each(["he", "en"] as const)("BusinessDashboard in %s", (locale) => {
  const m = catalogues[locale];
  const d = m.Dashboard;
  const prefix = locale === "he" ? "" : "/en";
  const at = (path: string) => `href="${prefix}/businesses/${ID}${path}"`;
  const draw = (over: Partial<DashboardData> = {}, business: Record<string, unknown> = {}) =>
    html(locale, <BusinessDashboard business={view(business)} data={data(over)} />);
  // One section of the page by its heading, so a line is looked for in its own card.
  const card = (out: string, heading: string) =>
    [...out.matchAll(/<section\b.*?<\/section>/gs)]
      .map((match) => match[0])
      .find((section) => section.includes(esc(heading))) ?? "";
  const filled = (text: string, values: Record<string, string>) =>
    Object.entries(values).reduce((out, [key, value]) => out.replace(`{${key}}`, value), text);

  it("heads the page with the business's name, one h1, and today by the business's clock", () => {
    // 22:30 UTC on the 30th is already Thursday the 31st in Israel.
    const out = draw({ now: new Date("2026-12-30T22:30:00Z") }, { name: "Dana <b>" });
    expect(out.match(/<h1\b/g)).toHaveLength(1);
    expect(out).toContain("<bdi>Dana &lt;b&gt;</bdi></h1>");
    expect(out).toContain(locale === "he" ? "יום חמישי, 31 בדצמבר" : "Thursday, December 31");
  });

  it("keeps the facts in one quiet line at the foot, Israel's time zone by its name", () => {
    const out = draw({}, { role: "viewer" });
    const facts = /<dl\b.*<\/dl>/s.exec(out)![0];
    expect(facts).toContain(esc(m.CreateBusiness.timeZoneIsrael));
    expect(facts).not.toContain("Asia/Jerusalem");
    for (const text of [d.timeZone, d.category, d.role, m.Categories.hair_salon]) {
      expect(facts).toContain(esc(text));
    }
    expect(facts).toContain(esc(m.Businesses.roleViewer));
    expect(out.indexOf("<dl")).toBeGreaterThan(out.lastIndexOf("<section"));
  });

  it("another time zone keeps its IANA name, left to right", () => {
    expect(draw({}, { time_zone: "Europe/London" })).toContain(
      '<bdi dir="ltr">Europe/London</bdi>',
    );
  });

  // ---- before the first publish ---------------------------------------------------------------------------------

  const fresh = (over: Partial<DashboardData> = {}) => ({ published: false as const, ...over });

  it("a business never published draws the go-live checklist, first and with the one next step (T365)", () => {
    const out = draw(fresh({ setup: "discovery" }));
    expect(out.indexOf(esc(m.GoLive.title))).toBeLessThan(out.indexOf("<dl"));
    expect(out.match(/<section\b/g)).toHaveLength(1);
    expect(out.match(/<a [^>]*\bbg-primary\b/g)).toHaveLength(1);
    // Neither card it replaces, nor what has nothing to say yet.
    for (const text of [d.setupTitle, d.status.unknown, d.waiting.title, d.today.title]) {
      expect(out).not.toContain(esc(text));
    }
    expect(out).not.toContain(esc(d.week.title));
  });

  // Null: neither read of the page said what is live (`dashboard.test.tsx`).
  it.each([{}, { published: null }] as const)("%j: no checklist", (over) => {
    expect(draw(over)).not.toContain(esc(m.GoLive.title));
  });

  it.each([
    [{ waiting: { rows: [row()], total: 1 } }],
    [{ waiting: null }],
    [{ suggestions: 2 }],
    [{ suggestions: null }],
    [{ unpublished: null }],
  ])("never published, %j: what waits is drawn", (over) => {
    expect(draw(fresh(over))).toContain(esc(d.waiting.title));
  });

  it.each([
    ["own", { items: [], total: 1, tomorrow: 0 }, true],
    ["own", null, true],
    ["own", { items: [], total: 0, tomorrow: 2 }, false],
    ["google", { items: [], total: 1, tomorrow: 0 }, false],
  ] satisfies [DashboardData["calendar"], DashboardData["today"], boolean][])(
    "never published, diary %s with %j: today's card %s",
    (calendar, today, drawn) => {
      const out = draw(fresh({ calendar, today }));
      expect(out.includes(esc(d.today.title))).toBe(drawn);
    },
  );

  // ---- the setup ------------------------------------------------------------------------------------------------

  it("says the step, the next one and the bar in words and for the eye", () => {
    const out = draw({ setup: "discovery" });
    const step = filled(m.Setup.announce.step, {
      step: "2",
      total: "4",
      name: m.Setup.steps.discovery,
    });
    expect(out).toContain(esc(step));
    expect(out).toContain(esc(filled(d.setupNext, { name: m.Setup.steps.review })));
    expect(out).toContain('style="width:50%"');
  });

  it.each([
    ["ready", { version: 1 }],
    // Published without the setup agent: a setup that never started is not "unfinished" (review U7).
    ["created", { version: 1 }],
  ] as const)("setup %s and published: no setup card", (setup, published) => {
    const out = draw({ setup, published });
    expect(out).not.toContain(esc(m.Setup.title));
    expect(out).not.toContain(esc(d.setupUnknown));
    expect(out).not.toContain(`class="${esc(buttonVariants())}"`);
  });

  it("an unfinished setup stays even after a publish, below whether she works (review U7)", () => {
    const out = draw({ setup: "review" });
    expect(out.indexOf(esc(d.status.live))).toBeGreaterThan(0);
    expect(out.indexOf(esc(d.setupTitle))).toBeGreaterThan(out.indexOf(esc(d.status.live)));
  });

  it("published, and the setup could not be read: the same quiet line, below the status (review C2)", () => {
    const out = draw({ setup: null });
    expect(out).toContain(esc(d.setupUnknown));
    expect(out.indexOf(esc(d.setupUnknown))).toBeGreaterThan(out.indexOf(esc(d.status.live)));
  });

  it("a viewer sees the progress and no setup button", () => {
    const out = draw({ setup: "discovery" }, { role: "viewer" });
    expect(out).toContain('style="width:50%"');
    expect(out).not.toContain(`class="${esc(buttonVariants())}"`);
  });

  it("a setup that could not be read says so, with the way there", () => {
    const out = draw({ setup: null, published: null });
    expect(out).toContain(esc(d.setupUnknown));
    expect(out).toContain(at("/setup"));
  });

  // ---- is she working -------------------------------------------------------------------------------------------

  it.each([
    [{}, "live", null],
    [{ whatsapp: "simulator" }, "live", null],
    [{ whatsapp: "not_connected" }, "whatsappNone", "/integrations"],
    [{ whatsapp: "needs_reconnect" }, "whatsappReconnect", "/integrations"],
    [{ whatsapp: null }, "unknown", null],
    [{ published: null }, "unknown", null],
  ] as const)("%j: the status is %s", (over, status, fix) => {
    const out = card(draw(over), d.status[status]);
    expect(out).toContain(`>${esc(d.status[status])}</h2>`);
    const links = [...out.matchAll(/<a href="([^"]*)"/g)].map((a) => a[1]);
    expect(links).toEqual(fix === null ? [] : [`${prefix}/businesses/${ID}${fix}`]);
  });

  it.each([
    [{}, ["connected", "google"], "version"],
    [{ whatsapp: "simulator", calendar: "own" }, ["simulator", "own"], "version"],
    [
      { whatsapp: "needs_reconnect", calendar: "google_reconnect" },
      ["needs_reconnect", "google_reconnect"],
      "version",
    ],
    [
      { whatsapp: "not_connected", calendar: "google_none" },
      ["not_connected", "google_none"],
      "version",
    ],
    [
      { whatsapp: null, calendar: null, published: null },
      ["whatsappUnknown", "calendarUnknown"],
      "versionUnknown",
    ],
  ] as const)("%j: the chips", (over, chips, version) => {
    const out = draw(over);
    for (const chip of chips) expect(out).toContain(esc(d.chips[chip]));
    expect(out).toContain(esc(filled(d.chips[version], { version: "12" })));
  });

  // ---- what waits -----------------------------------------------------------------------------------------------

  it("names up to three who wait, each opening her chat, and links to all when there are more", () => {
    const rows = [1, 2, 3, 4].map((n) =>
      row({ conversation_id: CHAT.replace(/^5555/, `000${n}`) }),
    );
    const out = card(draw({ waiting: { rows, total: 7 } }), d.waiting.title);
    expect(out.match(/•••-4821/g)).toHaveLength(3);
    expect(out).toContain(`${at(`/conversations?chat=${CHAT.replace(/^5555/, "0001")}`)}`);
    expect(out).toContain(at("/conversations?filter=paused"));
    expect(out).toContain(esc(filled(d.waiting.all, { count: "7" })));
    // Her words are text, never markup, and "how long ago" is by the page's clock.
    expect(out).toContain("&lt;b&gt;שלום&lt;/b&gt;");
    expect(out).not.toContain("<b>");
    expect(out).toContain(locale === "he" ? "לפני 12 דקות" : "12 minutes ago");
    expect(out).not.toContain(esc(d.waiting.none));
  });

  it("a message that was not text is named by its kind, a customer with no number as such", () => {
    const rows = [
      row({ last_message_preview: null, last_message_kind: "audio", phone_last4: null }),
    ];
    const out = draw({ waiting: { rows, total: 1 } });
    expect(out).toContain(esc(m.Conversations.kind.audio));
    expect(out).toContain(esc(m.Conversations.list.noNumber));
    expect(out).not.toContain("filter=paused");
  });

  it.each([
    ["a".repeat(119), false],
    ["a".repeat(120), true],
    // By code points, as the API cuts: 60 of these are 120 UTF-16 units.
    ["😀".repeat(60), false],
  ])("a message of two lines at most, with an ellipsis where the API cut it (%#)", (text, cut) => {
    const rows = [row({ last_message_preview: text })];
    const out = card(draw({ waiting: { rows, total: 1 } }), d.waiting.title);
    const line = /<span class="([^"]*\bline-clamp-2\b[^"]*)">(.*?)<\/span>/.exec(out)!;
    expect(line[2]).toBe(`<bdi>&quot;${text}${cut ? "…" : ""}&quot;</bdi>`);
  });

  // U6: in words that read right for one and two.
  it.each([
    [20, "עכשיו", "just now"],
    [60, "לפני דקה", "1 minute ago"],
    [120, "לפני שתי דקות", "2 minutes ago"],
    [3600, "לפני שעה", "1 hour ago"],
    [7200, "לפני שעתיים", "2 hours ago"],
    [18000, "לפני 5 שעות", "5 hours ago"],
    [86400, "לפני יום", "1 day ago"],
    [172800, "לפני יומיים", "2 days ago"],
    [777600, "לפני 9 ימים", "9 days ago"],
  ])("a wait of %i seconds", (seconds, he, en) => {
    const at = new Date(Date.parse("2026-12-31T10:00:00Z") - seconds * 1000).toISOString();
    const rows = [row({ last_message_at: at })];
    const out = card(draw({ waiting: { rows, total: 1 } }), d.waiting.title);
    expect(out).toContain(`>${locale === "he" ? he : en}</span>`);
  });

  it("an owner sees the suggestions that wait and the changes not published", () => {
    // With the version the publish view names, whether or not the page's own read of it came.
    const over = { suggestions: 3, unpublished: { version: 12 }, published: null };
    const out = card(draw(over), d.waiting.title);
    expect(out).toContain(at("/details"));
    expect(out).toContain(at("/publish"));
    expect(out).toContain(esc(d.waiting.unpublished));
    expect(out).toContain(esc(filled(d.waiting.unpublishedText, { version: "12" })));
    expect(out).not.toContain(esc(d.waiting.none));
  });

  it.each(["viewer", "operator"] as const)("a %s sees neither of the two", (role) => {
    const over = { suggestions: 3, unpublished: { version: 12 } };
    const out = card(draw(over, { role }), d.waiting.title);
    expect(out).not.toContain(at("/details"));
    expect(out).not.toContain(at("/publish"));
    expect(out).toContain(esc(d.waiting.none));
  });

  it("nothing waits: one calm line", () => {
    expect(card(draw(), d.waiting.title)).toContain(esc(d.waiting.none));
  });

  // T394: the page is drawn before the list was asked, so it does not say yet that nothing waits; who fits is said by the
  // line itself (`diary-waitlist-screen.test.tsx`).
  it("with a waiting list, says that it is checking it, and never yet 'nothing waits'", () => {
    const out = card(draw({ waitlist: true }), d.waiting.title);
    expect(out).toContain(esc(d.waiting.waitlistAsking));
    expect(out).not.toContain(esc(d.waiting.none));
    expect(card(draw({ waitlist: true, suggestions: 2 }), d.waiting.title)).not.toContain(
      esc(d.waiting.waitlistAsking),
    );
    // Before the first publish a hidden card stays hidden.
    expect(draw(fresh({ waitlist: true }))).not.toContain(esc(d.waiting.title));
  });

  it.each([
    [{ waiting: null }, "chatsUnknown"],
    [{ suggestions: null }, "suggestionsUnknown"],
    [{ unpublished: null }, "unpublishedUnknown"],
  ] as const)("%j: its own line, never 'nothing waits'", (over, line) => {
    const out = card(draw(over), d.waiting.title);
    expect(out).toContain(esc(d.waiting[line]));
    expect(out).not.toContain(esc(d.waiting.none));
  });

  // ---- today ----------------------------------------------------------------------------------------------------

  const booking = {
    id: "1",
    starts_at: "2026-12-31T08:00:00Z",
    ends_at: null,
    customer_name: "<i>נועה</i>",
    service_name: "תספורת",
  };

  it("Google: her bookings by the business's clock, said to be only hers, with the way to Google", () => {
    const out = card(draw({ today: { items: [booking], total: 3, tomorrow: 4 } }), d.today.title);
    expect(out).toContain('<bdi dir="ltr">10:00</bdi>');
    expect(out).toContain("&lt;i&gt;נועה&lt;/i&gt;");
    expect(out).toContain(">3</span>");
    expect(out).toContain(esc(d.today.onlyHers));
    expect(out).toContain('href="https://calendar.google.com/calendar/"');
    expect(out).toContain(locale === "he" ? "מחר: 4 תורים." : "Tomorrow: 4 appointments.");
    expect(out).toContain(
      locale === "he" ? "יש עוד שני תורים היום." : "2 more appointments today.",
    );
  });

  it("our diary: from and to, the way to the diary, and no word of Google", () => {
    const own = { ...booking, ends_at: "2026-12-31T08:45:00Z" };
    const out = card(
      draw({ calendar: "own", today: { items: [own], total: 1, tomorrow: 0 } }),
      d.today.title,
    );
    expect(out).toContain("10:00–10:45");
    expect(out).toContain(at("/diary"));
    expect(out).not.toContain("Google");
  });

  it.each(["google", "own"] as const)(
    "%s: the first 6 of the day, then how many more (review U4)",
    (calendar) => {
      const items = Array.from({ length: 20 }, (_, n) => ({ ...booking, id: String(n) }));
      const out = card(draw({ calendar, today: { items, total: 20, tomorrow: 0 } }), d.today.title);
      expect(out.match(/<li\b/g)).toHaveLength(6);
      expect(out).toContain(">20</span>");
      expect(out).toContain(
        locale === "he" ? "יש עוד 14 תורים היום." : "14 more appointments today.",
      );
      expect(out).toContain(calendar === "own" ? at("/diary") : "calendar.google.com");
    },
  );

  it("a name in the other direction stays at the start of its column (review U1)", () => {
    const items = [{ ...booking, service_name: "Balayage" }];
    const out = card(draw({ today: { items, total: 1, tomorrow: 0 } }), d.today.title);
    // The column does not stretch its `<bdi>`s, which take their direction from their own words.
    const column = /<span class="([^"]*)"><bdi class="font-semibold">/.exec(out)![1]!.split(" ");
    expect(column).toEqual(expect.arrayContaining(["flex-col", "items-start"]));
  });

  it("an empty day: one line, tomorrow in words, no zero", () => {
    const out = card(draw(), d.today.title);
    expect(out).toContain(esc(d.today.none));
    expect(out).toContain(locale === "he" ? "מחר אין תורים." : "No appointments tomorrow.");
    expect(out).not.toMatch(/>0</);
  });

  it("an unreadable day says so", () => {
    const out = card(draw({ today: null }), d.today.title);
    expect(out).toContain(esc(d.today.unknown));
    expect(out).not.toContain(esc(d.today.none));
  });

  it.each(["google_none", "google_reconnect"] as const)(
    "%s: no way to Google's calendar, one line that she cannot book, linked to the connections",
    (calendar) => {
      const today = { items: [booking], total: 1, tomorrow: 0 };
      const out = card(draw({ calendar, today }), d.today.title);
      expect(out).not.toContain("calendar.google.com");
      expect(out).not.toContain(esc(d.today.openGoogle));
      expect(out).toContain(esc(d.today.noCalendar));
      expect(out).toContain(at("/integrations"));
      // What she already booked still shows.
      expect(out).toContain('<bdi dir="ltr">10:00</bdi>');
    },
  );

  it("the demo calendar: a chip of its own, and no word of Google or that she cannot book", () => {
    const today = { items: [booking], total: 1, tomorrow: 0 };
    const out = draw({ calendar: "demo", today });
    expect(out).toContain(esc(d.chips.demo));
    const list = card(out, d.today.title);
    expect(list).toContain('<bdi dir="ltr">10:00</bdi>');
    expect(list).not.toContain("Google");
    expect(list).not.toContain(esc(d.today.noCalendar));
    expect(list).not.toContain(at("/integrations"));
  });

  it("a calendar that could not be read: neither the way to Google nor that she cannot book", () => {
    const out = card(draw({ calendar: null }), d.today.title);
    expect(out).not.toContain("calendar.google.com");
    expect(out).not.toContain(esc(d.today.noCalendar));
    expect(out).not.toContain(at("/integrations"));
  });

  // ---- the last 7 days ------------------------------------------------------------------------------------------

  const tile = (out: string, metric: string) =>
    new RegExp(`<li data-metric="${metric}".*?</li>`, "s").exec(out)?.[0] ?? "";

  // "The week before", as the catalogue says it for that number.
  const before = (metric: (typeof METRICS)[number], count: number) => {
    const t = createTranslator({ locale, messages: m, namespace: "Dashboard.week" });
    return esc(t(`metrics.${metric}.previous`, { count }));
  };

  it.each(METRICS)("%s: the week before reads right for none, one, two and many", (metric) => {
    const said = [0, 1, 2, 27].map((count) => {
      const previous = { ...OVERVIEW.previous!, [metric]: count };
      const out = tile(draw({ overview: { ...OVERVIEW, previous } }), metric);
      expect(out).toContain(before(metric, count));
      return before(metric, count);
    });
    if (locale === "he") {
      // One and two are words, and none is not "0".
      expect(said.slice(0, 3).join(" ")).not.toMatch(/\d/);
      expect(new Set(said).size).toBe(4);
    } else {
      expect(said[0]).toBe("None the week before");
    }
    expect(said[3]).toContain("27");
  });

  it.each([
    ["customers", "34", "27", "+26%", "up", 'data-tone="brand"', "26"],
    ["bookings", "11", "8", "+38%", "up", 'data-tone="brand"', "38"],
    ["handoffs", "5", "6", "-17%", "down", 'data-tone="neutral"', "17"],
    ["unanswered", "4", "9", "-56%", "down", 'data-tone="brand"', "56"],
  ] as const)(
    "%s: %s, against %s: %s, in words too",
    (metric, count, previous, signed, direction, tone, percent) => {
      const out = tile(draw(), metric);
      expect(out).toContain(`>${count}</span>`);
      expect(out).toContain(before(metric, Number(previous)));
      expect(out).toContain(`<bdi dir="ltr" aria-hidden="true">${signed}</bdi>`);
      expect(out).toContain(tone);
      expect(out).toContain(`data-change="${direction}"`);
      expect(out).toContain(esc(filled(d.week[direction], { percent })));
      expect(out).toContain("<svg");
      expect(out).toContain(esc(d.week.metrics[metric].title));
    },
  );

  it("more unanswered is a warning, and no change has no arrow", () => {
    const week = { ...OVERVIEW.week, unanswered: 12, customers: 27 };
    const out = draw({ overview: { ...OVERVIEW, week } });
    expect(tile(out, "unanswered")).toContain('data-tone="warning"');
    expect(tile(out, "customers")).toContain(">0%</bdi>");
    expect(tile(out, "customers")).not.toContain("<svg");
    expect(tile(out, "customers")).toContain(esc(d.week.same));
  });

  it("a small week before gives the two numbers and no per cent; none, no comparison", () => {
    const small = draw({
      overview: { ...OVERVIEW, previous: { ...OVERVIEW.previous!, customers: 4 } },
    });
    expect(tile(small, "customers")).toContain(before("customers", 4));
    expect(tile(small, "customers")).not.toContain("%");
    const none = tile(draw({ overview: { ...OVERVIEW, previous: null } }), "customers");
    expect(none).not.toContain("%");
    expect(none).not.toContain(before("customers", 27));
  });

  it("the tile's link is a target of its own, and says what it opens (review U5, U8)", () => {
    const link = /<a href="[^"]*filter=unanswered" class="([^"]*)">([^<]*)<\/a>/.exec(
      tile(draw(), "unanswered"),
    )!;
    expect(link[1]!.split(" ")).toEqual(expect.arrayContaining(["inline-flex", "min-h-11"]));
    expect(link[2]).toBe(
      locale === "he" ? "לשיחות עם שאלות בלי תשובה" : "Chats with unanswered questions",
    );
  });

  it("links the unanswered questions to the inbox's filter", () => {
    expect(tile(draw(), "unanswered")).toContain(at("/conversations?filter=unanswered"));
    const week = { ...OVERVIEW.week, unanswered: 0 };
    expect(draw({ overview: { ...OVERVIEW, week } })).not.toContain("filter=unanswered");
  });

  it("a bar a day with its number over it and in words, today emphasised", () => {
    const out = draw();
    expect(out.match(/data-bar="day"/g)).toHaveLength(6);
    expect(out.match(/data-bar="today"/g)).toHaveLength(1);
    expect(out).toContain(locale === "he" ? "9 לקוחות" : "9 customers");
    expect(out).toContain(`>${esc(d.week.chartToday)}</span>`);
  });

  it.each([
    [{ overview: null }, "unknown"],
    [{ overview: { ...OVERVIEW, has_chats: false } }, "noChats"],
  ] as const)("%j: one line and no tiles", (over, line) => {
    const out = card(draw(over), d.week.title);
    expect(out).toContain(esc(d.week[line]));
    expect(out).not.toContain("data-metric");
    expect(out).not.toContain("data-bar");
  });

  it("is not drawn before the first publish", () => {
    expect(draw({ published: false })).not.toContain(esc(d.week.title));
  });
});
