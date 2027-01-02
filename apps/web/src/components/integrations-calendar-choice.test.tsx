// "היומן לתורים" on "חיבורים" (T390): Google Calendar and our own diary as one choice, rendered to markup in both
// locales. Which card says it is in use, where the one link to the switch is, and what Google's card says while it is not the one
// used. The switch has a page of its own (`diary-switch-screen.test.tsx`).
import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID, view } from "../test-support/businesses";
import type { CalendarCard as CardView } from "../api/integrations";
import type { DiaryMode } from "../api/diary";

const dialog = vi.hoisted(() => ({ props: null as null | Record<string, unknown> }));
vi.mock("../business/integrations-actions", () => ({
  connectCalendarAction: vi.fn(),
  checkCalendarAction: vi.fn(),
  disconnectCalendarAction: vi.fn(),
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ replace: vi.fn() }),
}));
vi.mock("./integrations-whatsapp-card", () => ({
  WhatsappCard: ({ wide }: { wide?: boolean }) => (wide ? "[wide]" : "[narrow]"),
  WhatsappLoadError: () => null,
}));
vi.mock("@aibos/ui", async (original) => ({
  ...(await original<typeof import("@aibos/ui")>()),
  ConfirmDialog: (props: Record<string, unknown>) => {
    dialog.props = props;
    return null;
  },
}));

import { IntegrationsScreen } from "./integrations-screen";

const CONNECTED: CardView = {
  status: "connected",
  account_email: "salon.test@example.com",
  capabilities: ["check_availability", "create_booking"],
  connected_at: "2026-12-12T08:30:00Z",
  last_checked_at: "2026-12-12T09:15:00Z",
  last_check_code: "ok",
};
const RECONNECT: CardView = { ...CONNECTED, status: "needs_reconnect" };

describe.each(["he", "en"] as const)("the choice of a calendar in %s", (locale) => {
  const m = catalogues[locale].Diary.mode;
  const c = catalogues[locale].Integrations.calendar;
  const draw = (
    mode: DiaryMode | null,
    card: CardView | null = CONNECTED,
    { configured = true, notice = null as null | "connected", paused = false } = {},
  ) => {
    const out = html(
      locale,
      <IntegrationsScreen
        business={view()}
        view={{ configured, google_calendar: card }}
        whatsapp={{ configured: true, whatsapp: null, simulator: false }}
        notice={notice}
        diary={{ mode, paused, draft: null }}
      />,
    );
    const split = out.indexOf("data-own-diary");
    return { out, google: out.slice(0, split), own: out.slice(split) };
  };
  const uses = (out: string) => [...out.matchAll(/data-use="(\w+)"/g)].map((use) => use[1]);
  const switches = (out: string) =>
    [...out.matchAll(/href="([^"]+)" data-switch-to="(\w+)"/g)].map((to) => {
      expect(to[1]).toBe(`${locale === "he" ? "" : "/en"}/businesses/${ID}/diary/switch`);
      return to[2];
    });

  it("says which one is in use, and has the one switch on the other", () => {
    const google = draw("google");
    expect(uses(google.google)).toEqual(["here"]);
    expect(uses(google.own)).toEqual(["other"]);
    expect(switches(google.google)).toEqual([]);
    expect(switches(google.own)).toEqual(["own"]);
    expect(google.own).not.toContain(esc(m.openDiary));
    // What was in our diary before going back to Google is read there.
    expect(google.own).toMatch(
      new RegExp(`href="[^"]*/businesses/${ID}/diary"[^>]*>${esc(m.readDiary)}<`),
    );

    const own = draw("own");
    expect(uses(own.google)).toEqual(["other"]);
    expect(uses(own.own)).toEqual(["here"]);
    expect(switches(own.google)).toEqual(["google"]);
    expect(switches(own.own)).toEqual([]);
    expect(own.own).toContain(esc(m.openDiary));
    expect(own.out).not.toContain(esc(m.readDiary));
  });

  it.each([
    ["not connected", null, true, "waiting"],
    ["needs a reconnect", RECONNECT, true, "waiting"],
    ["not set up on this machine", CONNECTED, false, "unreachable"],
  ] as const)("Google chosen and %s: a warning, never 'in use'", (_, card, configured, strip) => {
    const { google } = draw("google", card, { configured });
    expect(uses(google)).toEqual([strip]);
    expect(google).toContain(esc(m.use[strip]));
    expect(google).not.toContain(esc(m.use.here));
  });

  it("a copy back to Google that has not finished: both cards say so, and the link goes on with it", () => {
    const { google, own } = draw("own", CONNECTED, { paused: true });
    expect(uses(google)).toEqual(["copying"]);
    expect(uses(own)).toEqual(["paused"]);
    expect(switches(google)).toEqual(["google"]);
    expect(google).toContain(esc(m.goOn));
    expect(own).not.toContain(esc(m.use.here));
    // She books nowhere meanwhile, so nothing is ticked as what she does now.
    expect(own).toContain('data-capabilities="later"');
    expect(own).toContain(esc(m.canUnknown));
    expect(own).not.toContain(esc(m.canNow));
    expect(draw("own").own).toContain('data-capabilities="now"');
  });

  it("our diary in use: Google's card does not say that she books there or that she stopped", () => {
    const connected = draw("own").google;
    expect(connected).toContain('data-capabilities="later"');
    expect(connected).toContain(esc(c.canTitleUnused));
    // It can still be checked and disconnected, and the question says that the appointments are not affected.
    expect(connected).toContain(esc(c.check));
    expect(dialog.props).toMatchObject({ description: c.dialog.descriptionUnused });

    const reconnect = draw("own", RECONNECT).google;
    expect(reconnect).toContain(esc(c.unusedText.needs_reconnect));
    expect(reconnect).not.toContain(esc(c.stateText.needs_reconnect));
    expect(draw("own", null).google).toContain(esc(c.unusedText.not_connected));

    const landed = draw("own", CONNECTED, { notice: "connected" }).google;
    expect(landed).toContain(esc(c.unusedText.connected));
    expect(landed).not.toContain(esc(c.notices.connected.text));
  });

  it("Google in use: its words stay as they were", () => {
    const { google } = draw("google", CONNECTED, { notice: "connected" });
    expect(google).toContain('data-capabilities="now"');
    expect(google).toContain(esc(c.notices.connected.text));
    expect(dialog.props).toMatchObject({ description: c.dialog.description });
  });

  it("the mode could not be read: says so, neither is in use, and there is no switch", () => {
    const { out } = draw(null, CONNECTED, { notice: "connected" });
    expect(out).toContain(esc(m.loadError));
    expect(uses(out)).toEqual([]);
    expect(switches(out)).toEqual([]);
    // Nothing on the cards takes a side either.
    expect(out).toContain(esc(c.canTitleUnknown));
    for (const side of [c.canTitle, c.notices.connected.text, m.canNow, m.canLater])
      expect(out).not.toContain(`>${esc(side)}<`);
    expect(dialog.props).toMatchObject({ description: c.dialog.descriptionUnknown });
    expect(draw(null, RECONNECT).out).not.toContain(esc(c.stateText.needs_reconnect));
    expect(draw(null, null).out).not.toContain(esc(c.stateText.not_connected));
  });

  it("the two cards are one level under their heading, and WhatsApp has a row of its own", () => {
    const { out } = draw("google");
    const headings = [...out.matchAll(/<h([1-4])\b[^>]*>(.*?)<\/h\1>/gs)].map((h) => [h[1], h[2]]);
    expect(headings).toContainEqual(["2", esc(m.title)]);
    expect(headings).toContainEqual(["3", esc(c.name)]);
    expect(headings).toContainEqual(["3", esc(m.ownName)]);
    expect(out).toContain("[wide]");
  });

  it("with no choice to show, the page keeps its two cards side by side and says nothing of our diary", () => {
    const out = html(
      locale,
      <IntegrationsScreen
        business={view()}
        view={{ configured: true, google_calendar: CONNECTED }}
        whatsapp={{ configured: true, whatsapp: null, simulator: false }}
        notice={null}
      />,
    );
    expect(out).toContain("[narrow]");
    expect(out).not.toContain(esc(m.ownName));
    expect(uses(out)).toEqual([]);
  });
});
