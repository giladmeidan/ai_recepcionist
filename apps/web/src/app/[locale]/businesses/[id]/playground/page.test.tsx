import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectToSignIn } from "../../../../../auth/session";
import { redirectTarget } from "../../../../../auth/test-support";
import { catalogues, esc, html, ID } from "../../../../../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ readVersions: vi.fn(), readChat: vi.fn() }));
vi.mock("../../../../../api/chat", () => api);
const business = vi.hoisted(() => ({
  loadBusiness: vi.fn(),
  real: undefined as unknown as (typeof import("../../../../../business/load"))["loadBusiness"],
}));
vi.mock("../../../../../business/load", async (original) => {
  const real = await original<typeof import("../../../../../business/load")>();
  business.real = real.loadBusiness;
  return { ...real, loadBusiness: business.loadBusiness };
});
vi.mock("../../../../../chat/actions", () => ({
  startChatAction: vi.fn(),
  readChatAction: vi.fn(),
}));
vi.mock("next-intl/server", () => ({
  getTranslations: async ({
    locale,
    namespace,
  }: {
    locale: "he" | "en";
    namespace: "Playground";
  }) => {
    const group = catalogues[locale][namespace] as unknown as Record<string, string>;
    return (key: string) => group[key];
  },
}));

import PlaygroundPage, { generateMetadata } from "./page";

const CHAT = "33333333-3333-4333-8333-333333333333";
const VERSIONS = {
  status: "ok",
  truncated: false,
  versions: [
    { version: 3, is_live: false, published_at: "2026-12-03T12:00:00Z" },
    { version: 2, is_live: true, published_at: "2026-12-03T11:00:00Z" },
    { version: 1, is_live: false, published_at: "2026-12-03T10:00:00Z" },
  ],
};
const view = (over: object = {}) => ({
  status: "ok",
  chat: {
    conversation_id: CHAT,
    channel: "playground",
    version: 1,
    greeting: "שלום מהגרסה הראשונה",
    running: false,
    started_at: "2026-12-03T12:00:00Z",
    turns: [
      {
        turn: 1,
        customer_text: "היי",
        state: "replied",
        reply: {
          outcome: "answered",
          parts: [{ type: "text", text: "היי לך" }],
          facts: [],
          dropped_facts: 0,
        },
      },
    ],
    ...over,
  },
});
const params = (locale: string) => ({ params: Promise.resolve({ locale, id: ID }) });
const draw = async (
  locale: "he" | "en",
  query: Record<string, string | string[] | undefined> = {},
) =>
  html(locale, await PlaygroundPage({ ...params(locale), searchParams: Promise.resolve(query) }));

const as = (role: string) =>
  business.loadBusiness.mockResolvedValue({ status: "ok", business: { id: ID, role } });
const optionsOf = (out: string) =>
  [...out.matchAll(/<option value="([^"]*)"([^>]*)>([^<]*)<\/option>/g)].map((o) => [
    o[1],
    o[3],
    ...(o[2]!.includes("selected") ? ["selected"] : []),
  ]);

beforeEach(() => {
  vi.clearAllMocks();
  as("owner");
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: "tok" });
  api.readVersions.mockResolvedValue(VERSIONS);
  api.readChat.mockResolvedValue(view());
});

describe.each(["he", "en"] as const)("the playground page in %s", (locale) => {
  const m = catalogues[locale].Playground;
  const publish = `${locale === "he" ? "" : "/en"}/businesses/${ID}/publish`;

  it.each(["owner", "administrator"])(
    "with no chat in the address, for an %s: the picker (the draft first, the live version selected), the button, and the empty state",
    async (role) => {
      as(role);
      const out = await draw(locale);
      expect(out).toContain(`<h1 class="text-h1">${m.title}</h1>`);
      expect(optionsOf(out)).toEqual([
        ["draft", m.versionDraft],
        ["3", m.versionOld.replace("{version}", "3")],
        ["", m.versionLive.replace("{version}", "2"), "selected"],
        ["1", m.versionOld.replace("{version}", "1")],
      ]);
      expect(out).toMatch(/<label[^>]*>[^<]*<\/label>/);
      expect(out).toContain(m.versionLabel);
      // The button names the version it will open: the live one is picked at first.
      expect(out).toContain(`>${m.newChatOn.replace("{version}", "2")}</button>`);
      expect(out).toContain(esc(m.empty));
      expect(out).not.toContain("<textarea");
      expect(api.readChat).not.toHaveBeenCalled();
    },
  );

  it.each(["operator", "viewer"])("an %s has no draft to pick (T368)", async (role) => {
    as(role);
    const out = await draw(locale);
    expect(optionsOf(out).map(([value]) => value)).toEqual(["3", "", "1"]);
    expect(out).not.toContain(m.versionDraft);
  });

  it("the picker is a start-time choice only: it is not in the chat's own form", async () => {
    const out = await draw(locale, { chat: CHAT });
    expect(out.match(/<select\b/g)).toHaveLength(1);
    const composer = /<form[^>]*>(?:(?!<\/form>).)*<textarea.*?<\/form>/s.exec(out)![0];
    expect(composer).not.toContain("<select");
  });

  // T221 (ux M1): one primary per view. With a chat open, sending is the primary and a new chat is secondary; on a
  // phone the picker and the button are two full-width rows, so neither is cut off nor wraps.
  it("the new-chat button is the primary with no chat, secondary beside an open one; picker and button stack on a phone", async () => {
    const button = (out: string) =>
      new RegExp(`<button [^>]*>${m.newChatOn.replace("{version}", "\\d")}</button>`).exec(out)![0];
    expect(button(await draw(locale))).toMatch(/data-variant="default"/);
    const open = await draw(locale, { chat: CHAT });
    expect(button(open)).toMatch(/data-variant="secondary"/);
    expect(/class="([^"]*)"/.exec(button(open))![1]!.split(" ")).toContain("max-sm:w-full");
    const picker = /<form [^>]*class="([^"]*)"[^>]*>(?:(?!<\/form>).)*<select/s
      .exec(open)![1]!
      .split(" ");
    expect(picker).toEqual(expect.arrayContaining(["flex-col", "sm:flex-row"]));
    expect(picker).not.toContain("flex-nowrap");
  });

  it("with a chat in the address: its greeting, its turns and the composer, on the chat's own version", async () => {
    const out = await draw(locale, { chat: CHAT });
    expect(api.readChat).toHaveBeenCalledExactlyOnceWith("tok", ID, CHAT);
    expect(out).toContain("שלום מהגרסה הראשונה");
    expect(out).toContain("היי לך");
    // Version 1 is not the live one (2 is), and the page says so above the chat.
    expect(out).toContain(m.chatOnOld.replace("{version}", "1"));
    expect(out).not.toContain(m.chatOnLive.replace("{version}", "1"));
    expect(out).toContain(m.versionLabel);
    expect(out).toContain("<textarea");
    expect(out).toContain(`>${m.composerLabel}</label>`);
    expect(out).toContain(m.composerHint);
    expect(out).not.toContain(esc(m.empty));
  });

  it("has the live regions in the page from the start, empty, so a message is announced when it comes", async () => {
    const out = await draw(locale, { chat: CHAT });
    expect(out.match(/<div role="alert"[^>]*><\/div>/g)?.length).toBeGreaterThanOrEqual(2);
    expect(out.match(/<div role="status" class="sr-only"><\/div>/g)).toHaveLength(2);
  });

  it.each(["operator", "viewer"])(
    "never published, for an %s: says what to do and links to the publish screen, and has no picker",
    async (role) => {
      as(role);
      api.readVersions.mockResolvedValue({ ...VERSIONS, versions: [] });
      const out = await draw(locale);
      expect(out).toContain(m.neverPublished);
      expect(out).toContain(`href="${publish}"`);
      expect(out).not.toContain("<select");
      expect(out).not.toContain("<textarea");
    },
  );

  it.each(["owner", "administrator"])(
    "never published, for an %s: the draft is picked and the button names it (T368)",
    async (role) => {
      as(role);
      api.readVersions.mockResolvedValue({ ...VERSIONS, versions: [] });
      const out = await draw(locale);
      expect(optionsOf(out)).toEqual([["draft", m.versionDraft, "selected"]]);
      expect(out).toContain(`>${m.newChatOnDraft}</button>`);
      expect(out).toContain(esc(m.draftHelp));
      expect(out).not.toContain(m.neverPublished);
    },
  );

  it("a reload of a draft chat is marked as one, with nothing live too (T368)", async () => {
    api.readVersions.mockResolvedValue({ ...VERSIONS, versions: [] });
    api.readChat.mockResolvedValue(view({ version: null }));
    const out = await draw(locale, { chat: CHAT });
    expect(out).toContain(esc(m.chatOnDraft));
    expect(out).toContain(esc(m.chatOnDraftHelp));
    expect(out).toContain("<textarea");
  });

  // T368: the bar of a draft chat says "after a change, start a new chat", so the button beside it opens the draft.
  it("a reload of a draft chat keeps the draft picked, beside the live version", async () => {
    api.readChat.mockResolvedValue(view({ version: null }));
    const out = await draw(locale, { chat: CHAT });
    expect(optionsOf(out).filter((option) => option[2] === "selected")).toEqual([
      ["draft", m.versionDraft, "selected"],
    ]);
    expect(out).toContain(`>${m.newChatOnDraft}</button>`);
  });

  it("the composer is described by the chat bar's words, and by its hint", async () => {
    api.readChat.mockResolvedValue(view({ version: null }));
    const out = await draw(locale, { chat: CHAT });
    const [bar, hint] = /<textarea[^>]*aria-describedby="([^"]*)"/.exec(out)![1]!.split(" ");
    expect(hint).toBeTruthy();
    const described = new RegExp(`<div id="${bar}"[^>]*>(.*?)</div>`, "s").exec(out)![1]!;
    expect(described).toContain(esc(m.chatOnDraftHelp));
  });

  // A move inside the business does not run the layout (T371): the page's own reads send a session that ended to
  // sign-in, and the way back is this page. The real `loadBusiness`, whose own way back is "סקירה".
  it("an ended session comes back here, not to the business's first page", async () => {
    business.loadBusiness.mockImplementation(business.real);
    session.requireUser.mockImplementation(async (at: "he" | "en", path: string) =>
      redirectToSignIn(at, path),
    );
    expect(await redirectTarget(() => draw(locale))).toBe(
      `${locale === "he" ? "" : "/en"}/sign-in?next=%2Fbusinesses%2F${ID}%2Fplayground`,
    );
  });

  it("the business cannot be read: the page's error state, with no picker", async () => {
    business.loadBusiness.mockResolvedValue({ status: "error" });
    const out = await draw(locale);
    expect(out).toMatch(/<p role="alert"[^>]*>[^<]+<\/p>/);
    expect(out).not.toContain("<select");
  });

  it("a chat that is not there (or not this business's): says so and still offers a new one", async () => {
    api.readChat.mockResolvedValue({ status: "not_found" });
    const out = await draw(locale, { chat: CHAT });
    expect(out).toContain(esc(m.chatGone));
    expect(out).toContain(`>${m.newChatOn.replace("{version}", "2")}</button>`);
    expect(out).not.toContain("<textarea");
  });

  it("a chat that cannot be read: an error with a retry of this page, not a new chat's silence", async () => {
    api.readChat.mockResolvedValue({ status: "error" });
    const out = await draw(locale, { chat: CHAT });
    expect(out).toContain(esc(m.chatLoadError));
    // The retry comes back to this chat, not to an empty page.
    expect(out).toContain(
      `href="${locale === "he" ? "" : "/en"}/businesses/${ID}/playground?chat=${CHAT}"`,
    );
    expect(out).toContain(`>${m.tryAgain}</a>`);
  });

  // T371: a move from another page does not run the layout, so the page says it too.
  it("the business is not theirs any more: the 404", async () => {
    api.readVersions.mockResolvedValue({ status: "not_found" });
    await expect(draw(locale)).rejects.toMatchObject({
      digest: expect.stringContaining("404"),
    });
  });

  it("the versions cannot be read: the page's error state with a retry of it", async () => {
    api.readVersions.mockResolvedValue({ status: "error" });
    const out = await draw(locale);
    expect(out).toContain(`<h1 class="text-h1">${m.title}</h1>`);
    expect(out).toMatch(/<p role="alert"[^>]*>[^<]+<\/p>/);
    expect(out).not.toContain("<select");
  });

  it("the versions cannot be read, with a chat in the address: the retry keeps the chat", async () => {
    api.readVersions.mockResolvedValue({ status: "error" });
    const out = await draw(locale, { chat: CHAT });
    expect(out).toContain(
      `href="${locale === "he" ? "" : "/en"}/businesses/${ID}/playground?chat=${CHAT}"`,
    );
  });

  it("says when older versions are left out of the picker", async () => {
    api.readVersions.mockResolvedValue({ ...VERSIONS, truncated: true });
    expect(await draw(locale)).toContain(m.versionsTruncated);
    expect(await draw(locale)).toContain(m.versionHelp);
  });

  it.each([
    ["a chat id that is not an id", { chat: "../../x" }],
    ["two chat ids", { chat: [CHAT, CHAT] }],
    ["a query that is not ours", { other: CHAT }],
  ])("%s is a page with no chat, and asks the API for none", async (_name, query) => {
    const out = await draw(locale, query);
    expect(out).toContain(esc(m.empty));
    expect(api.readChat).not.toHaveBeenCalled();
  });

  it("a signed-out reader is sent to sign-in and back here", async () => {
    api.readVersions.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => draw(locale))).toBe(
      `${locale === "he" ? "" : "/en"}/sign-in?next=%2Fbusinesses%2F${ID}%2Fplayground`,
    );
  });
});

describe("the page's title and its neighbours", () => {
  it("has its title in each language, and none for a locale that is not ours", async () => {
    expect(await generateMetadata(params("he"))).toEqual({
      title: catalogues.he.Playground.pageTitle,
    });
    expect(await generateMetadata(params("en"))).toEqual({
      title: catalogues.en.Playground.pageTitle,
    });
    expect(await generateMetadata(params("fr"))).toEqual({});
  });
});
