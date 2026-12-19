// The Google Calendar card of "חיבורים" (T303), rendered to markup in both locales: every state, who has the buttons,
// each notice a connect lands with, and what the disconnect's dialog is given. The app has no DOM test environment:
// `useActionState` is a stand-in here, so a test can say that an action is running (the three are asked for in the
// order connect, check, disconnect). Escape ignored while the dialog is busy is proven in the browser (e2e).
import { beforeEach, describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID, view } from "../test-support/businesses";
import type { CalendarCard as CardView, IntegrationsView } from "../api/integrations";
import { NOTICES, type Notice } from "../business/calendar-callback";
import type { CalendarActionState } from "../business/integrations-actions";

const dialog = vi.hoisted(() => ({ props: null as null | Record<string, unknown> }));
const actions = vi.hoisted(() => ({ calls: 0, pending: [false, false, false] }));
vi.mock("react", async (original) => {
  const real = await original<typeof import("react")>();
  return {
    ...real,
    useActionState: (action: unknown, start: unknown) => [
      start,
      action,
      actions.pending[actions.calls++ % 3],
    ],
  };
});
vi.mock("../business/integrations-actions", () => ({
  connectCalendarAction: vi.fn(),
  checkCalendarAction: vi.fn(),
  disconnectCalendarAction: vi.fn(),
}));
const router = vi.hoisted(() => ({ replace: vi.fn() }));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => router,
}));
// The WhatsApp card (T318) has its own file; here it is out of the screen so these tests are about the calendar's.
vi.mock("./integrations-whatsapp-card", () => ({
  WhatsappCard: () => null,
  WhatsappLoadError: () => null,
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

import { ActionResult } from "./integrations-calendar-card";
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
  actions.calls = 0;
  actions.pending = [false, false, false];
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
        whatsapp={{ configured: true, whatsapp: null, simulator: false }}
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
      "Outlook",
      "חיבור ספק",
      "תורים חוזרים",
    ]) {
      expect(out).not.toContain(left);
    }
  });

  it("every state shows the official Calendar logo once, decorative, before the heading, with no placeholder", () => {
    const states = [
      draw({ google_calendar: CONNECTED }),
      draw({ google_calendar: { ...CONNECTED, status: "needs_reconnect" as const } }),
      draw(),
      draw({ configured: false }),
    ];
    for (const out of states) {
      const card = out.slice(out.indexOf("data-calendar-state"));
      const logo =
        '<img src="/google-calendar.png" alt="" width="32" height="32" aria-hidden="true"';
      expect(card.split(logo)).toHaveLength(2);
      expect(card.indexOf(logo)).toBeLessThan(card.indexOf("<h2"));
      expect(card).not.toContain(">G<");
    }
  });

  it("connected: the address, the primary calendar, what she can and cannot do, the events line, the check", () => {
    const out = draw({ google_calendar: CONNECTED });
    expect(out).toContain('data-calendar-state="connected"');
    // The address breaks before its "@" when it does not fit, never inside a word.
    expect(out).toContain(`<bdi dir="ltr">salon.test<wbr/>@example.com</bdi>`);
    expect(out).toContain('data-capabilities="now"');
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

  // UX1: the checks are for what she does now; in any other state the same two are what she will do once connected.
  it.each([
    ["needs_reconnect", { google_calendar: { ...CONNECTED, status: "needs_reconnect" as const } }],
    ["not_connected", {}],
    ["not_set_up", { configured: false }],
    [
      "connected here, not set up on this machine",
      { configured: false, google_calendar: CONNECTED },
    ],
  ] as const)("%s: what she can do is said as for later, with no check mark", (_, integrations) => {
    const out = draw(integrations);
    const block = /<div[^>]*data-capabilities="([a-z]+)"[^>]*>(.*?)<\/ul>/s.exec(out)!;
    expect(block[1]).toBe("later");
    expect(block[2]).toContain(esc(c.canTitleLater));
    expect(block[2]).not.toContain(esc(c.canTitle) + "<");
    expect(block[2]).not.toContain('d="M3.5 8.5l3 3 6-7"');
    expect(block[2]).toContain('<circle cx="8" cy="8" r="5">');
  });

  // UX6: someone who cannot connect is told the fact, not asked to connect.
  it.each(["operator", "viewer"])("%s on a business with no calendar reads a fact", (role) => {
    const out = draw({}, { role });
    expect(out).toContain(esc(c.stateText.not_connected_read));
    expect(out).not.toContain(esc(c.stateText.not_connected));
  });

  // UX7: a connection this machine cannot use has one paragraph for its state.
  it("a connection on a machine that is not set up says only that", () => {
    for (const status of ["connected", "needs_reconnect"] as const) {
      const out = draw({ configured: false, google_calendar: { ...CONNECTED, status } });
      expect([...out.matchAll(/data-state-text/g)]).toHaveLength(1);
      expect(out).toContain(esc(c.stateText.not_set_up));
      expect(out).not.toContain(esc(c.stateText.needs_reconnect));
    }
  });

  // m7: while the disconnect runs, the dialog is busy (no cancel, Escape ignored: the kit) and nothing else can start;
  // the notice a connect landed with is gone as soon as anything is done here (UX2).
  it("while the disconnect runs: the dialog is busy, every button is off, the notice is hidden", () => {
    actions.pending = [false, false, true];
    const out = draw({ google_calendar: CONNECTED }, { notice: "connected" });
    expect(dialog.props).toMatchObject({ loading: true });
    const tags = [...out.matchAll(/<button\b[^>]*>/g)].map((b) => b[0]);
    expect(tags).toHaveLength(2);
    for (const tag of tags) expect(tag).toContain('disabled=""');
    expect(out).not.toContain("data-notice");
  });

  it("the last check that Google did not answer is said in the last-check line", () => {
    const out = draw({ google_calendar: { ...CONNECTED, last_check_code: "unavailable" } });
    const line = /<dd[^>]*data-last-check[^>]*>(.*?)<\/dd>/s.exec(out)![1]!;
    expect(line).toContain(esc(c.checkResult.unavailable));
  });

  // UX4: a failure is an alert, read at once; a success a status. Both regions are always there, empty until said.
  it.each([
    [{ status: "checked", code: "unavailable" }, "alert", c.result.checked.unavailable],
    [{ status: "checked", code: "invalid_grant" }, "alert", c.result.checked.invalid_grant],
    [{ status: "forbidden" }, "alert", c.result.forbidden],
    [{ status: "gone" }, "alert", c.result.gone],
    [{ status: "unavailable" }, "alert", c.result.unavailable],
    [{ status: "error" }, "alert", c.result.error],
    [{ status: "checked", code: "ok" }, "status", c.result.checked.ok],
    [{ status: "disconnected", revoked: true }, "status", c.result.disconnected],
    [{ status: "disconnected", revoked: false }, "status", c.result.disconnectedNotRevoked],
  ] as const)("the result %j is a %s", (said, role, text) => {
    const out = html(locale, <ActionResult said={said as CalendarActionState} />);
    const filled = new RegExp(
      `<p role="${role}"[^>]*data-result="${said.status}"[^>]*>${esc(text)}</p>`,
    );
    expect(out).toMatch(filled);
    const other = role === "alert" ? "status" : "alert";
    expect(out).toContain(`<p role="${other}" class="sr-only"></p>`);
  });

  it("with nothing done, both regions are there and empty", () => {
    const out = html(locale, <ActionResult said={{ status: "idle" }} />);
    expect(out).toBe('<p role="status" class="sr-only"></p><p role="alert" class="sr-only"></p>');
  });

  // A booking that met `invalid_grant` marks the calendar after a check that was fine: no "תקין" beside the red pill.
  it("needs reconnect after a check that was fine: the last check is its time, not its result", () => {
    const out = draw({
      google_calendar: { ...CONNECTED, status: "needs_reconnect", last_check_code: "ok" },
    });
    const line = /<dd[^>]*data-last-check[^>]*>(.*?)<\/dd>/s.exec(out)![1]!;
    expect(line).not.toContain(esc(c.checkResult.ok));
    expect(line).toMatch(/2026/);
    // A check that found the reconnect says so.
    const found = draw({
      google_calendar: {
        ...CONNECTED,
        status: "needs_reconnect",
        last_check_code: "invalid_grant",
      },
    });
    expect(/<dd[^>]*data-last-check[^>]*>(.*?)<\/dd>/s.exec(found)![1]).toContain(
      esc(c.checkResult.invalid_grant),
    );
  });
});
