// The Google Calendar card of "חיבורים" (T303), rendered to markup in both locales: every state, who has the buttons,
// each notice a connect lands with, and what the disconnect's dialog is given. The app has no DOM test environment;
// the dialog's own behaviour (Escape ignored while busy) is the kit's, and the browser's in the e2e test.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID, view } from "../test-support/businesses";
import type { CalendarCard as CardView, IntegrationsView } from "../api/integrations";
import { NOTICES, type Notice } from "../business/calendar-callback";

const dialog = vi.hoisted(() => ({ props: null as null | Record<string, unknown> }));
vi.mock("../business/integrations-actions", () => ({
  connectCalendarAction: vi.fn(),
  checkCalendarAction: vi.fn(),
  disconnectCalendarAction: vi.fn(),
}));
vi.mock("@aibos/ui", async (original) => {
  const real = await original<typeof import("@aibos/ui")>();
  return {
    ...real,
    ConfirmDialog: (props: Record<string, unknown>) => {
      dialog.props = props;
      return null;
    },
  };
});

import { IntegrationsScreen } from "./integrations-screen";

const EMAIL = "salon.test@example.com";
const CONNECTED: CardView = {
  status: "connected",
  account_email: EMAIL,
  capabilities: ["check_availability", "create_booking"],
  connected_at: "2026-12-12T08:30:00Z",
  last_checked_at: "2026-12-12T09:15:00Z",
  last_check_code: "ok",
};

beforeEach(() => {
  dialog.props = null;
});

describe.each(["he", "en"] as const)("the Google Calendar card in %s", (locale) => {
  const m = catalogues[locale].Integrations;
  const c = m.calendar;
  const draw = (
    integrations: Partial<IntegrationsView> = {},
    { role = "owner", notice = null }: { role?: string; notice?: Notice | null } = {},
  ) =>
    html(
      locale,
      <IntegrationsScreen
        business={view({ role })}
        view={{ configured: true, google_calendar: null, ...integrations }}
        notice={notice}
      />,
    );
  const buttons = (out: string) =>
    [...out.matchAll(/<button\b[^>]*>(.*?)<\/button>/gs)].map((b) => b[1]!.replace(/<[^>]+>/g, ""));

  it("has the header, its line about secrets, and nothing the brief leaves out", () => {
    const out = draw();
    expect(out).toContain(`<h1 class="text-h1 text-foreground">${esc(m.title)}</h1>`);
    expect(out).toContain(esc(m.lead));
    for (const left of [
      "קו טלפון",
      "בדיקות תקינות",
      "בשלב הבא",
      "WhatsApp",
      "Outlook",
      "חיבור ספק",
      "תורים חוזרים",
    ]) {
      expect(out).not.toContain(left);
    }
  });

  it("connected: the address, the primary calendar, what she can and cannot do, the events line, the check", () => {
    const out = draw({ google_calendar: CONNECTED });
    expect(out).toContain('data-calendar-state="connected"');
    expect(out).toMatch(new RegExp(`<bdi dir="ltr"[^>]*>${EMAIL}</bdi>`));
    for (const text of [
      c.primary,
      c.status.connected,
      c.canTitle,
      c.can.check_availability,
      c.can.create_booking,
      c.cannot,
      c.notSupported,
      c.events,
      c.connectedAt,
      c.lastCheck,
      c.checkResult.ok,
    ]) {
      expect(out).toContain(esc(text));
    }
    expect(buttons(out)).toEqual([c.check, c.disconnect]);
    expect(dialog.props).toMatchObject({
      open: false,
      tone: "destructive",
      loading: false,
      title: c.dialog.title,
      confirmLabel: c.dialog.confirm,
    });
  });

  it("needs reconnect: says so and offers the reconnect and the disconnect", () => {
    const out = draw({
      google_calendar: {
        ...CONNECTED,
        status: "needs_reconnect",
        last_check_code: "invalid_grant",
      },
    });
    expect(out).toContain('data-calendar-state="needs_reconnect"');
    expect(out).toContain(esc(c.status.needs_reconnect));
    expect(out).toContain(esc(c.stateText.needs_reconnect));
    expect(buttons(out)).toEqual([c.reconnect, c.disconnect]);
  });

  it("not connected: the connect, and the form posts the locale and the business only", () => {
    const out = draw();
    expect(out).toContain('data-calendar-state="not_connected"');
    expect(out).toContain(esc(c.stateText.not_connected));
    expect(buttons(out)).toEqual([c.connect]);
    const form = /<form\b.*?<\/form>/s.exec(out)![0];
    expect([...form.matchAll(/name="(\w+)" value="([^"]*)"/g)].map((f) => [f[1], f[2]])).toEqual([
      ["locale", locale],
      ["business", ID],
    ]);
    expect(out).not.toContain(c.connectedAt);
  });

  it("not set up on this machine: says so, and no button", () => {
    const out = draw({ configured: false });
    expect(out).toContain('data-calendar-state="not_set_up"');
    expect(out).toContain(esc(c.status.not_set_up));
    expect(out).toContain(esc(c.stateText.not_set_up));
    expect(buttons(out)).toEqual([]);
    // A connection made elsewhere can still be disconnected; nothing that needs Google is offered.
    const made = draw({ configured: false, google_calendar: CONNECTED });
    expect(buttons(made)).toEqual([c.disconnect]);
  });

  it.each(["operator", "viewer"])("%s reads the card and has no button", (role) => {
    for (const card of [null, CONNECTED]) {
      const out = draw({ google_calendar: card }, { role });
      expect(buttons(out)).toEqual([]);
      expect(out).not.toContain("<form");
      expect(out).toContain(esc(c.readOnly));
    }
  });

  it("administrator acts like the owner", () => {
    expect(buttons(draw({ google_calendar: CONNECTED }, { role: "administrator" }))).toEqual([
      c.check,
      c.disconnect,
    ]);
  });

  it.each(NOTICES.map((notice) => [notice]))("the notice %s is said in plain words", (notice) => {
    const out = draw({}, { notice });
    const words = c.notices[notice as keyof typeof c.notices];
    expect(out).toContain(`data-notice="${notice}"`);
    expect(out).toContain(esc(words.title));
    expect(out).toContain(esc(words.text));
    const good = notice === "connected" || notice === "reconnected";
    expect(out).toMatch(new RegExp(`data-tone="${good ? "success" : "warning"}"`));
  });

  it("never shows a code or a raw outcome", () => {
    const out = draw({ google_calendar: CONNECTED }, { notice: "missing_scope" });
    expect(out).not.toMatch(/missing_scope<|>missing_scope|invalid_grant</);
  });
});
