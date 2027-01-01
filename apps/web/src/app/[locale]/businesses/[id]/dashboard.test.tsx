import { AuthRetryableFetchError } from "@supabase/supabase-js";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../../../../auth/test-support";
import {
  catalogues,
  esc,
  expectHeaderAccountEntries,
  expectHeaderFrame,
  expectNoAccountEntries,
  expectSidebarAccountEntries,
  html,
  ID,
  view,
} from "../../../../test-support/businesses";

// React `cache` does not cache outside a server render, so the unit tests give it a per-"request"
// memo: `requests.reset()` starts a new request. Without this the "one API call per request" test
// could not tell a cached call from two.
const requests = vi.hoisted(() => {
  const memos: Map<string, unknown>[] = [];
  return { memos, reset: () => memos.forEach((memo) => memo.clear()) };
});
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  cache: <F extends (...args: never[]) => unknown>(fn: F): F => {
    const memo = new Map<string, unknown>();
    requests.memos.push(memo);
    return ((...args: never[]) => {
      const key = JSON.stringify(args);
      if (!memo.has(key)) memo.set(key, fn(...args));
      return memo.get(key);
    }) as F;
  },
}));
const at = vi.hoisted(() => ({ path: "/" }));
vi.mock("next/navigation", async (original) => ({
  ...(await import("../../../../test-support/navigation")).withNavigation(
    await original<typeof import("next/navigation")>(),
    () => at.path,
  ),
  // The page redraws itself (T366), which needs a router outside Next.
  useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }),
}));
const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ getBusiness: vi.fn() }));
vi.mock("../../../../api/businesses", () => api);
const brainApi = vi.hoisted(() => ({ readBrain: vi.fn(), readLiveVersion: vi.fn() }));
vi.mock("../../../../api/brain", () => brainApi);
const proposalsApi = vi.hoisted(() => ({ countWaiting: vi.fn(), readProposals: vi.fn() }));
vi.mock("../../../../api/proposals", () => proposalsApi);
const onboardingApi = vi.hoisted(() => ({ readSession: vi.fn(), readStatus: vi.fn() }));
vi.mock("../../../../api/onboarding", () => onboardingApi);
const diaryApi = vi.hoisted(() => ({ readDiaryMode: vi.fn(), readAppointments: vi.fn() }));
vi.mock("../../../../api/diary", () => diaryApi);
vi.mock("../../../../business/go-live-actions", () => ({
  answerBookingAction: vi.fn(),
  readGoLiveAction: vi.fn(),
}));
const pageApi = vi.hoisted(() => ({
  readInbox: vi.fn(),
  countWaitingChats: vi.fn(),
  readWhatsapp: vi.fn(),
  readPublishView: vi.fn(),
  readBusinessOverview: vi.fn(),
}));
vi.mock("../../../../api/conversations", () => ({
  readInbox: pageApi.readInbox,
  countWaitingChats: pageApi.countWaitingChats,
}));
vi.mock("../../../../api/whatsapp", () => ({ readWhatsapp: pageApi.readWhatsapp }));
vi.mock("../../../../api/snapshots", () => ({ readPublishView: pageApi.readPublishView }));
vi.mock("../../../../api/overview", () => ({
  readBusinessOverview: pageApi.readBusinessOverview,
}));
vi.mock("next-intl/server", () => ({ getTranslations: vi.fn() }));

import { AuthUnavailableError, redirectToSignIn } from "../../../../auth/session";
import BusinessLayout from "./layout";
import BusinessPage from "./page";

const layout = (locale: string, id: string) =>
  BusinessLayout({ params: Promise.resolve({ locale, id }), children: <main>page body</main> });
const page = (locale: string, id: string) =>
  BusinessPage({ params: Promise.resolve({ locale, id }) });
const is404 = { digest: expect.stringContaining("404") };

beforeEach(() => {
  requests.reset();
  at.path = "/";
  brainApi.readBrain.mockReset();
  brainApi.readBrain.mockResolvedValue({
    status: "ok",
    brain: { location: null, calendar: "google" },
  });
  diaryApi.readDiaryMode.mockReset();
  diaryApi.readDiaryMode.mockResolvedValue({ status: "ok", mode: "google" });
  proposalsApi.countWaiting.mockReset();
  proposalsApi.countWaiting.mockResolvedValue({ status: "ok", waiting: 0 });
  session.requireUser.mockReset();
  api.getBusiness.mockReset();
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: "tok" });
  api.getBusiness.mockResolvedValue({ status: "ok", business: view() });
  onboardingApi.readSession.mockReset();
  onboardingApi.readSession.mockResolvedValue({ status: "error" });
  onboardingApi.readStatus.mockReset();
  onboardingApi.readStatus.mockResolvedValue({ status: "error" });
  brainApi.readLiveVersion.mockReset();
  brainApi.readLiveVersion.mockResolvedValue({ status: "ok", live: null });
  diaryApi.readAppointments.mockReset();
  diaryApi.readAppointments.mockResolvedValue({ status: "ok", entries: [] });
  for (const read of Object.values(pageApi)) read.mockReset();
  pageApi.countWaitingChats.mockResolvedValue({ status: "ok", waiting: 0 });
  pageApi.readInbox.mockResolvedValue({
    status: "ok",
    page: { rows: [], totals: { waiting: 0 }, next_cursor: null },
  });
  pageApi.readWhatsapp.mockResolvedValue({
    status: "ok",
    view: { configured: true, whatsapp: { status: "connected" }, simulator: false },
  });
  pageApi.readPublishView.mockResolvedValue({
    status: "ok",
    view: { live: { version: 1 }, unchanged: true, changes: null, gates: GATES },
  });
  pageApi.readBusinessOverview.mockResolvedValue({ status: "ok", overview: OVERVIEW });
});

// A new business: no important detail is there yet.
const GATES = [
  "document",
  "critical_facts",
  "critical_conflicts",
  "handoff",
  "calendar",
  "whatsapp",
  "simulation",
].map((id) => ({ id, passed: id !== "critical_facts", items: [], apart: [] }));

const OVERVIEW = {
  today_date: "2026-12-31",
  has_chats: false,
  week: { customers: 0, bookings: 0, handoffs: 0, unanswered: 0, days: [] },
  previous: null,
  today: { items: [], total: 0 },
  tomorrow: 0,
};

// The malformed ids of A9 (c) and A10: the check runs first, so nothing else is called.
const MALFORMED = [
  "not-a-uuid",
  "123",
  ID.replaceAll("-", ""),
  `${ID}0`,
  ID.slice(0, -1),
  "%20",
  " ",
  `${ID}\n`,
];

describe.each([
  ["layout", layout],
  ["page", page],
] as const)("dashboard %s: the id check", (_name, render) => {
  it.each(MALFORMED)(
    "answers not-found for %j without a session check or an API call",
    async (id) => {
      await expect(render("he", id)).rejects.toMatchObject(is404);
      await expect(render("en", id)).rejects.toMatchObject(is404);
      expect(session.requireUser).not.toHaveBeenCalled();
      expect(api.getBusiness).not.toHaveBeenCalled();
    },
  );

  it("is a 404 for a locale that does not exist, and checks no session", async () => {
    await expect(render("xx", ID)).rejects.toMatchObject(is404);
    expect(session.requireUser).not.toHaveBeenCalled();
  });

  it("uses the id in lower case for the session path and the API", async () => {
    await render("en", ID.toUpperCase());
    expect(session.requireUser).toHaveBeenCalledWith("en", `/businesses/${ID}`);
    expect(api.getBusiness).toHaveBeenCalledWith("tok", ID);
  });

  it("checks the session before asking the API, with the user's token", async () => {
    await render("he", ID);
    expect(session.requireUser).toHaveBeenCalledWith("he", `/businesses/${ID}`);
    expect(session.requireUser.mock.invocationCallOrder[0]).toBeLessThan(
      api.getBusiness.mock.invocationCallOrder[0] ?? 0,
    );
    expect(api.getBusiness).toHaveBeenCalledWith("tok", ID);
  });

  it.each([
    ["he", `/sign-in?next=%2Fbusinesses%2F${ID}`],
    ["en", `/en/sign-in?next=%2Fbusinesses%2F${ID}`],
  ])(
    "signed out (%s): redirects to sign-in with a next built from the id, no API call",
    async (locale, target) => {
      session.requireUser.mockImplementation((l: "he", path: string) => redirectToSignIn(l, path));
      expect(await redirectTarget(() => render(locale, ID.toUpperCase()))).toBe(target);
      expect(api.getBusiness).not.toHaveBeenCalled();
    },
  );

  it.each([
    ["he", `/sign-in?next=%2Fbusinesses%2F${ID}`],
    ["en", `/en/sign-in?next=%2Fbusinesses%2F${ID}`],
  ])("redirects to sign-in when the API refuses the token (%s)", async (locale, target) => {
    api.getBusiness.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => render(locale, ID))).toBe(target);
  });

  it("answers not-found when the API says 404 (another user's business or an id that does not exist)", async () => {
    api.getBusiness.mockResolvedValue({ status: "not_found" });
    await expect(render("he", ID)).rejects.toMatchObject(is404);
    await expect(render("en", ID)).rejects.toMatchObject(is404);
  });

  it.each(MALFORMED.slice(0, 2))(
    "a malformed id while signed out is still a 404, not a redirect (%j)",
    async (id) => {
      session.requireUser.mockImplementation((l: "he", path: string) => redirectToSignIn(l, path));
      await expect(render("he", id)).rejects.toMatchObject(is404);
    },
  );

  it("does not swallow other errors", async () => {
    session.requireUser.mockRejectedValue(new AuthRetryableFetchError("x", 0));
    await expect(render("en", ID)).rejects.toBeInstanceOf(AuthRetryableFetchError);
  });
});

describe.each(["he", "en"] as const)("dashboard in %s", (locale) => {
  const m = catalogues[locale];
  const prefix = locale === "he" ? "" : "/en";

  // T073: the dashboard is the one page with the sidebar instead of the header. The page's column is
  // beside it from `md`, below it on a phone, and can shrink (`min-w-0`), so a wide child does not
  // scroll the page sideways.
  it("layout: after its checks, the business's sidebar, then the page in its own column, with no header", async () => {
    api.getBusiness.mockResolvedValue({
      status: "ok",
      business: view({ name: "Dana Nails", category: "nail_studio" }),
    });
    const out = html(locale, await layout(locale, ID));
    expect(out).toMatch(/^<div class="[^"]*\bflex-1\b[^"]*\bmd:flex-row\b[^"]*"><nav /);
    const nav = /<nav\b.*<\/nav>/s.exec(out)![0];
    expect(nav).toContain("<bdi>Dana Nails</bdi>");
    expect(nav).toContain(m.Categories.nail_studio);
    expect(nav).toContain(`href="${prefix}/businesses/${ID}"`);
    expect(nav).not.toContain("page body");
    expect(out).toMatch(/<\/nav><div class="[^"]*\bmin-w-0\b[^"]*"><main>page body<\/main><\/div>/);
    expect(out).not.toContain("<header");
    // T075 D2/A4: the sidebar carries the account link and sign-out, once each.
    expectSidebarAccountEntries(out, locale);
  });

  // T074 and T102 criterion 18.
  it.each([
    ["the city", { status: "ok", brain: { location: { city: "חולון" } } }, "חולון"],
    [
      "the category while the address is not filled in",
      { status: "ok", brain: { location: null } },
      "",
    ],
    ["the category when the Brain cannot be read", { status: "error" }, ""],
  ])("layout: the sidebar shows %s", async (_name, read, city) => {
    brainApi.readBrain.mockResolvedValue(read);
    const nav = /<nav\b.*<\/nav>/s.exec(html(locale, await layout(locale, ID)))![0];
    expect(brainApi.readBrain).toHaveBeenCalledWith("tok", ID);
    expect(nav.includes(m.Categories.hair_salon)).toBe(city === "");
    expect(nav).toContain(city === "" ? m.Categories.hair_salon : `<bdi>${city}</bdi>`);
  });

  // T201 criterion 16: the badge is for who can decide, and no answer of the count breaks the page.
  it.each([
    ["owner", { status: "ok", waiting: 7 }, true],
    ["administrator", { status: "ok", waiting: 7 }, true],
    ["owner", { status: "ok", waiting: 0 }, false],
    ["owner", { status: "error" }, false],
    ["owner", { status: "not_found" }, false],
    ["owner", { status: "unauthenticated" }, false],
    ["operator", { status: "ok", waiting: 7 }, false],
    ["viewer", { status: "ok", waiting: 7 }, false],
  ])("layout: %s, count %j: badge %s", async (role, count, badge) => {
    api.getBusiness.mockResolvedValue({ status: "ok", business: view({ role }) });
    proposalsApi.countWaiting.mockResolvedValue(count);
    const out = html(locale, await layout(locale, ID));
    expect(out.includes("bg-warning-soft")).toBe(badge);
    expect(out).toContain("<main>page body</main>");
    const asks = role === "owner" || role === "administrator";
    expect(proposalsApi.countWaiting.mock.calls).toEqual(
      asks ? [["tok", ID, { timeoutMs: 2000 }]] : [],
    );
  });

  // T380: the number of customers who wait is there from the first draw, and an unread one breaks nothing.
  it.each([
    [{ status: "ok", waiting: 3 }, true],
    [{ status: "ok", waiting: 0 }, false],
    [{ status: "error" }, false],
  ])("layout: waiting chats %j: badge %s", async (count, badge) => {
    pageApi.countWaitingChats.mockResolvedValue(count);
    const out = html(locale, await layout(locale, ID));
    expect(/data-slot="badge"[^>]*>(?:<[^>]*>)*3</.test(out)).toBe(badge);
    expect(out).toContain("<main>page body</main>");
  });

  // T203 owner decision 5: until the setup is READY the dashboard links to the setup agent; a reader (who cannot start or
  // answer) gets no button. Before the first publish the checklist does (T365).
  const LIVE = { status: "ok", live: { version: 1, created_at: "2026-12-06T10:00:00Z" } };
  it.each([
    ["created", "owner", { status: "ok", live: null }, "setupStart"],
    ["discovery", "owner", LIVE, "setupLink"],
    ["sources", "administrator", LIVE, "setupLink"],
    ["ready", "owner", LIVE, null],
    ["created", "viewer", { status: "ok", live: null }, null],
    ["discovery", "operator", { status: "ok", live: null }, null],
    [null, "owner", { status: "ok", live: null }, "setupLink"],
  ] as const)(
    "page: setup %s, %s, live %j: the button says %s",
    async (state, role, live, words) => {
      api.getBusiness.mockResolvedValue({ status: "ok", business: view({ role }) });
      brainApi.readLiveVersion.mockResolvedValue(live);
      onboardingApi.readSession.mockResolvedValue(
        state === null
          ? { status: "error" }
          : { status: "ok", session: { state, started_at: null, has_sources: null, skipped: [] } },
      );
      const out = html(locale, await page(locale, ID));
      const link = new RegExp(
        `href="${prefix}/businesses/${ID}/setup" class="[^"]*\\bbg-primary\\b`,
      );
      expect(link.test(out)).toBe(words !== null);
      if (words !== null) expect(out).toContain(esc(m.Dashboard[words]));
      else expect(out).not.toMatch(/<a [^>]*\bbg-primary\b/);
    },
  );

  // T365: the checklist before the first publish, from the page's reads.
  it("page: never published, the checklist is drawn from the conditions, the connections and the Brain", async () => {
    const step = (out: string, id: string) =>
      new RegExp(`<li data-step="${id}" data-state="([a-z]+)"`).exec(out)?.[1];
    const drawn = async () => {
      requests.reset();
      return html(locale, await page(locale, ID));
    };
    let out = await drawn();
    expect(["brain", "booking", "whatsapp", "publish"].map((id) => step(out, id))).toEqual([
      "open",
      "open",
      "done",
      "open",
    ]);
    expect(step(out, "calendar")).toBeUndefined();
    brainApi.readBrain.mockResolvedValue({
      status: "ok",
      brain: { location: null, calendar: "none", configuration: { book: true } },
    });
    pageApi.readWhatsapp.mockResolvedValue({ status: "error" });
    out = await drawn();
    expect(["booking", "calendar", "whatsapp"].map((id) => step(out, id))).toEqual([
      "done",
      "open",
      "unknown",
    ]);
    pageApi.readPublishView.mockResolvedValue({ status: "error" });
    expect(step(await drawn(), "brain")).toBe("unknown");
  });

  // T366 criterion 6: no read but the business's can fail the page; the card it feeds says it could not check.
  it.each([
    ["WhatsApp", pageApi.readWhatsapp, m.Dashboard.chips.whatsappUnknown],
    ["the Brain's calendar", brainApi.readBrain, m.Dashboard.chips.calendarUnknown],
    ["the calendar's mode", diaryApi.readDiaryMode, m.Dashboard.today.unknown],
    ["the waiting customers", pageApi.readInbox, m.Dashboard.waiting.chatsUnknown],
    ["the suggestions", proposalsApi.countWaiting, m.Dashboard.waiting.suggestionsUnknown],
    ["the publish view", pageApi.readPublishView, m.Dashboard.waiting.unpublishedUnknown],
    ["the numbers", pageApi.readBusinessOverview, m.Dashboard.week.unknown],
  ])("page: %s cannot be read: the page stands, and says so", async (_name, read, line) => {
    brainApi.readLiveVersion.mockResolvedValue(LIVE);
    read.mockResolvedValue({ status: "error" });
    const out = html(locale, await page(locale, ID));
    expect(out).toContain(esc(line));
    expect(out).toContain("<h1 ");
    expect(out).not.toContain(esc(m.Dashboard.loadError));
  });

  // T365: the publish view says what is live too, so one of the two reads is enough; with neither it is not known.
  it.each(["owner", "viewer"])("page: a %s, the live version unread", async (role) => {
    api.getBusiness.mockResolvedValue({ status: "ok", business: view({ role }) });
    brainApi.readLiveVersion.mockResolvedValue({ status: "error" });
    const drawn = async () => {
      requests.reset();
      return html(locale, await page(locale, ID));
    };
    expect(await drawn()).toContain(esc(m.Dashboard.chips.version.replace("{version}", "1")));
    pageApi.readPublishView.mockResolvedValue({
      status: "ok",
      view: { live: null, unchanged: false, changes: null, gates: GATES },
    });
    expect(await drawn()).toContain(esc(m.GoLive.title));
    pageApi.readPublishView.mockResolvedValue({ status: "error" });
    const out = await drawn();
    expect(out).toContain(esc(m.Dashboard.chips.versionUnknown));
    expect(out).not.toContain(esc(m.GoLive.title));
  });

  // Review C1: what is behind booking is the Brain's word, the one that knows the demo calendar and a connection this
  // machine cannot use.
  it.each([
    ["google", "google"],
    ["needs_reconnect", "google_reconnect"],
    ["demo", "demo"],
    ["none", "google_none"],
  ] as const)("page: the calendar is %s", async (calendar, chip) => {
    brainApi.readLiveVersion.mockResolvedValue(LIVE);
    brainApi.readBrain.mockResolvedValue({ status: "ok", brain: { location: null, calendar } });
    const out = html(locale, await page(locale, ID));
    expect(out).toContain(esc(m.Dashboard.chips[chip]));
  });

  // Review Q3: which days our diary is asked for, by the business's clock (22:30 UTC on the 30th is the 31st there).
  it("page: our diary reads its appointments of the business's today and tomorrow", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(new Date("2026-12-30T22:30:00Z"));
      diaryApi.readDiaryMode.mockResolvedValue({ status: "ok", mode: "own" });
      diaryApi.readAppointments.mockResolvedValue({ status: "error" });
      expect(html(locale, await page(locale, ID))).toContain(esc(m.Dashboard.today.unknown));
      const [token, id, from, to] = diaryApi.readAppointments.mock.calls[0]!;
      expect([token, id]).toEqual(["tok", ID]);
      expect([from.toISOString(), to.toISOString()]).toEqual([
        "2026-12-30T22:00:00.000Z",
        "2027-01-01T22:00:00.000Z",
      ]);
    } finally {
      vi.useRealTimers();
    }
  });

  // T373: the mark in today's list, and the line under it that also counts who is past the rows shown.
  it("page: a gift due today is marked and said, from the read the page already makes", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(new Date("2026-12-31T06:00:00Z"));
      brainApi.readLiveVersion.mockResolvedValue(LIVE);
      diaryApi.readDiaryMode.mockResolvedValue({ status: "ok", mode: "own" });
      const entries = Array.from({ length: 7 }, (_, i) => ({
        id: `a${i}`,
        starts_at: `2026-12-31T0${i + 1}:00:00Z`,
        ends_at: `2026-12-31T0${i + 1}:30:00Z`,
        status: "booked",
        customer_name: "n",
        service_name: "s",
      }));
      const mark = { visit: 5, due: true, given: false, refusal: null };
      const gift = { visits: 5, gift: "x", marks: { a1: mark, a6: mark }, due_today: 2 };
      diaryApi.readAppointments.mockResolvedValue({ status: "ok", entries, gift });
      const out = html(locale, await page(locale, ID));
      // The seventh is past the six shown: one row is marked, two customers are counted.
      expect(out.match(/data-mark="gift"/g)).toHaveLength(1);
      expect(out).toContain(locale === "he" ? "לשני לקוחות" : "to 2 customers today");
      expect(diaryApi.readAppointments).toHaveBeenCalledTimes(1);

      requests.reset();
      diaryApi.readAppointments.mockResolvedValue({ status: "ok", entries, gift: null });
      const off = html(locale, await page(locale, ID));
      expect(off).not.toContain('data-mark="gift"');
      expect(off).not.toContain("data-gifts-due");
    } finally {
      vi.useRealTimers();
    }
  });

  // Review Q4: from the two reads to the page.
  it("page: the changes not published and the suggestions that wait come from their reads", async () => {
    brainApi.readLiveVersion.mockResolvedValue(LIVE);
    proposalsApi.countWaiting.mockResolvedValue({ status: "ok", waiting: 4 });
    pageApi.readPublishView.mockResolvedValue({
      status: "ok",
      view: { live: { version: 7 }, unchanged: false, changes: { rows: [{}] } },
    });
    const out = html(locale, await page(locale, ID));
    expect(out).toContain(esc(m.Dashboard.waiting.unpublishedText.replace("{version}", "7")));
    expect(out).toContain(`href="${prefix}/businesses/${ID}/publish"`);
    expect(out).toContain(locale === "he" ? "4 הצעות מחכות" : "4 suggestions wait");
    expect(out).toContain(`href="${prefix}/businesses/${ID}/details"`);
  });

  // Review Q7: how many wait is the inbox's total, not the rows of its first page.
  it("page: the number who wait is the total, however many rows came", async () => {
    pageApi.readInbox.mockResolvedValue({
      status: "ok",
      page: {
        rows: [
          {
            conversation_id: ID,
            phone_last4: "4821",
            customer_name: null,
            last_message_at: "2026-12-31T09:00:00Z",
            last_message_kind: "text",
            last_message_preview: "שלום",
          },
        ],
        totals: { waiting: 57 },
        next_cursor: "next",
      },
    });
    const out = html(locale, await page(locale, ID));
    expect(out).toContain(esc(m.Dashboard.waiting.all.replace("{count}", "57")));
  });

  // Review C3: the page's own reads are bounded, the live version's too.
  it("page: the live version is waited for no longer than the page's other reads", async () => {
    await page(locale, ID);
    expect(brainApi.readLiveVersion).toHaveBeenCalledWith("tok", ID, { timeoutMs: 5000 });
  });

  it.each(["viewer", "operator"])(
    "page: a %s's draw reads no suggestions, and the publish view only before the first publish",
    async (role) => {
      brainApi.readLiveVersion.mockResolvedValue(LIVE);
      api.getBusiness.mockResolvedValue({ status: "ok", business: view({ role }) });
      await page(locale, ID);
      expect(proposalsApi.countWaiting).not.toHaveBeenCalled();
      expect(pageApi.readPublishView).not.toHaveBeenCalled();
      expect(pageApi.readInbox).toHaveBeenCalledTimes(1);
      requests.reset();
      brainApi.readLiveVersion.mockResolvedValue({ status: "ok", live: null });
      await page(locale, ID);
      expect(pageApi.readPublishView).toHaveBeenCalledTimes(1);
    },
  );

  it("layout and page together: once each, and the page body holds neither", async () => {
    const out = html(
      locale,
      await BusinessLayout({
        params: Promise.resolve({ locale, id: ID }),
        children: await page(locale, ID),
      }),
    );
    expectSidebarAccountEntries(out, locale);
    expectNoAccountEntries(/<main\b.*<\/main>/s.exec(out)![0], locale);
  });

  // T348: our diary's entry is there only when the mode was read and is `own`; a failed read costs the entry only.
  it.each([
    ["own", { status: "ok", mode: "own" }, true],
    ["google", { status: "ok", mode: "google" }, false],
    ["unreadable", { status: "error" }, false],
  ])(
    "layout: with the mode %s the team's page is in the sidebar: %j",
    async (_n, answer, shown) => {
      diaryApi.readDiaryMode.mockResolvedValue(answer);
      const out = html(locale, await layout(locale, ID));
      expect(out.includes(`href="${prefix}/businesses/${ID}/diary/staff"`)).toBe(shown);
      expect(out).toContain("page body");
      expect(diaryApi.readDiaryMode).toHaveBeenCalledWith(expect.any(String), ID, {
        timeoutMs: 2000,
      });
    },
  );

  it("calls the API once for the layout and the page of one request", async () => {
    await layout(locale, ID);
    await page(locale, ID);
    expect(api.getBusiness).toHaveBeenCalledTimes(1);
    expect(brainApi.readBrain).toHaveBeenCalledTimes(1);
    // The card of who waits reads the customers; the badge asks for its number alone (T380).
    expect(pageApi.readInbox).toHaveBeenCalledTimes(1);
    expect(pageApi.countWaitingChats.mock.calls).toEqual([["tok", ID, { timeoutMs: 2000 }]]);
  });

  it.each([
    ["owner", "roleOwner"],
    ["administrator", "roleAdministrator"],
    ["operator", "roleOperator"],
    ["viewer", "roleViewer"],
  ] as const)(
    "shows the title with the name in <bdi>, and the time zone, category and %s role",
    async (role, key) => {
      api.getBusiness.mockResolvedValue({
        status: "ok",
        business: view({
          name: "Dana & <b>Sons</b>",
          role,
          category: "beauty_salon",
          time_zone: "Europe/London",
        }),
      });
      const out = html(locale, await page(locale, ID));
      const title = m.Dashboard.title.replace("<name></name>", "");
      expect(out).toMatch(
        new RegExp(
          `<h1 class="[^"]*">${title.trim()} ?(<!-- -->)?<bdi>Dana &amp; &lt;b&gt;Sons&lt;/b&gt;</bdi></h1>`,
        ),
      );
      expect(out).not.toContain("<b>");
      expect(out).toContain('<bdi dir="ltr">Europe/London</bdi>');
      expect(out).toContain(`<dd>${m.Categories.beauty_salon}</dd>`);
      expect(out).toContain(`<dd>${m.Businesses[key]}</dd>`);
    },
  );

  it("shows the error state when the API fails: title, alert, retry to this dashboard, the way back to the list, no business name", async () => {
    // The result carries a business with a distinctive name that a page which read it on the error
    // path would print (and that the page's own metadata and the session claims would never hold).
    api.getBusiness.mockResolvedValue({
      status: "error",
      business: view({ name: "LEAKED-NAME-XYZ", time_zone: "Mars/Base" }),
    });
    for (const element of [await layout(locale, ID), await page(locale, ID)]) {
      const out = html(locale, element);
      expect(out).toContain(`<h1 class="text-h1">${m.Dashboard.errorTitle}</h1>`);
      expect(out).toMatch(new RegExp(`<p role="alert"[^>]*>${esc(m.Dashboard.loadError)}</p>`));
      expect(out).toMatch(
        new RegExp(`<a href="${prefix}/businesses/${ID}"[^>]*>${m.Businesses.retry}</a>`),
      );
      // T075 D4: the button is not in the state's body; the layout's header carries it (below).
      const body = /<main\b.*<\/main>/s.exec(out)![0];
      expect(body).not.toContain("<form");
      expect(body).not.toContain("<button");
      expect(out).not.toContain("page body");
      expect(out).not.toContain("LEAKED-NAME-XYZ");
      expect(out).not.toContain("Mars/Base");
      expect(out).not.toContain("<bdi");
      // T073 D2: the way back to the list, as the page has no sidebar here.
      expect(out).toMatch(
        new RegExp(`<a [^>]*href="${prefix}/businesses"[^>]*>${m.Sidebar.allBusinesses}</a>`),
      );
    }
  });

  // T102 criterion 17: the layout draws this for every page under `[id]`, so the title and the retry are
  // the page's own, not the overview's.
  it.each([
    ["/details", "/details"],
    ["/details/services", "/details/services"],
  ])(
    "the error state of <id>%s is named after that page and retries it",
    async (subpath, retry) => {
      api.getBusiness.mockResolvedValue({ status: "error" });
      at.path = `${prefix}/businesses/${ID.toUpperCase()}${subpath}`;
      const out = html(locale, await layout(locale, ID));
      expect(out).toContain(`<h1 class="text-h1">${m.Sidebar.details}</h1>`);
      expect(out).not.toContain(`>${m.Dashboard.errorTitle}<`);
      expect(out).toContain(`<a href="${prefix}/businesses/${ID}${retry}"`);
      expect(brainApi.readBrain).not.toHaveBeenCalled();
    },
  );

  // T073 C6: no business was loaded, so there is none to put in a sidebar, whatever the result holds.
  it("the error state is in the header frame, never in the sidebar", async () => {
    api.getBusiness.mockResolvedValue({ status: "error", business: view() });
    expectHeaderFrame(html(locale, await layout(locale, ID)), locale);
  });

  // T075 D2/D4: the error state's way out. A forgotten prop here is an owner who cannot leave.
  it("the error state's header has the account link and the sign-out form, once each; the page's own error body has neither", async () => {
    api.getBusiness.mockResolvedValue({ status: "error", business: view() });
    const out = html(locale, await layout(locale, ID));
    expectHeaderFrame(out, locale);
    expectHeaderAccountEntries(out, locale);
    expect(out).not.toContain("<nav");
    expectNoAccountEntries(html(locale, await page(locale, ID)), locale);
  });

  it("shows the error state, with no redirect, when Auth is unavailable", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    const out = html(locale, await layout(locale, ID));
    expect(out).toContain(esc(m.Dashboard.loadError));
    expectHeaderFrame(out, locale);
    expectHeaderAccountEntries(out, locale);
    expect(api.getBusiness).not.toHaveBeenCalled();
  });
});

describe("dashboard: metadata", () => {
  it("has the page title from Dashboard.pageTitle, with no business name", async () => {
    const { getTranslations } = await import("next-intl/server");
    vi.mocked(getTranslations).mockImplementation(
      (async ({ locale }: { locale: "he" | "en" }) =>
        (key: string) =>
          (catalogues[locale].Dashboard as Record<string, unknown>)[key]) as never,
    );
    const { generateMetadata } = await import("./page");
    for (const locale of ["he", "en"] as const) {
      expect(await generateMetadata({ params: Promise.resolve({ locale, id: ID }) })).toEqual({
        title: catalogues[locale].Dashboard.pageTitle,
      });
    }
    expect(await generateMetadata({ params: Promise.resolve({ locale: "xx", id: ID }) })).toEqual(
      {},
    );
  });
});
