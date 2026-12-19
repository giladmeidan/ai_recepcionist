// The WhatsApp card of "חיבורים" (T318), rendered to markup in both locales: its four states, who has the form and the
// buttons, the token's field, every outcome of a connect and every code of a check, and what the disconnect's dialog is
// given. The app has no DOM test environment: `useActionState` is a stand-in, so a test can say that an action is
// running (the three are asked for in the order connect, check, disconnect). Escape ignored while the dialog is busy
// is proven in the browser (e2e).
import { beforeEach, describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import type { WhatsappNumber } from "../api/whatsapp";
import type { WhatsappActionState } from "../business/whatsapp-actions";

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
vi.mock("../business/whatsapp-actions", () => ({
  connectWhatsappAction: vi.fn(),
  checkWhatsappAction: vi.fn(),
  disconnectWhatsappAction: vi.fn(),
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

import {
  takesFocus,
  WhatsappCard,
  WhatsappLoadError,
  WhatsappResult,
} from "./integrations-whatsapp-card";

const NUMBER: WhatsappNumber = {
  id: "7a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
  status: "connected",
  phone_number_id: "104000000000001",
  display_phone_number: "972501234567",
  verified_name: "מספרת דנה",
  last_checked_at: "2026-12-17T09:15:00Z",
  last_check_code: "ok",
};
const REFUSED: WhatsappNumber = {
  ...NUMBER,
  status: "needs_reconnect",
  last_check_code: "token_refused",
};

beforeEach(() => {
  dialog.props = null;
  actions.calls = 0;
  actions.pending = [false, false, false];
});

describe.each(["he", "en"] as const)("the WhatsApp card in %s", (locale) => {
  const m = catalogues[locale].Integrations.whatsapp;
  const draw = ({
    card = null,
    manage = true,
    configured = true,
  }: { card?: WhatsappNumber | null; manage?: boolean; configured?: boolean } = {}) =>
    html(
      locale,
      <WhatsappCard
        businessId={ID}
        timeZone="Asia/Jerusalem"
        manage={manage}
        configured={configured}
        card={card}
      />,
    );
  const buttons = (out: string) =>
    [...out.matchAll(/<button\b[^>]*>(.*?)<\/button>/gs)].map((b) => b[1]!.replace(/<[^>]+>/g, ""));

  it("every state and the load error show the official WhatsApp logo once, decorative, before the heading", () => {
    const states = [
      draw({ card: NUMBER }),
      draw({ card: REFUSED }),
      draw(),
      draw({ configured: false }),
      html(locale, <WhatsappLoadError />),
    ];
    for (const out of states) {
      const card = out.slice(out.indexOf("data-whatsapp-state"));
      const logo =
        '<img src="/whatsapp-glyph.svg" alt="" width="32" height="32" aria-hidden="true"';
      expect(card.split(logo)).toHaveLength(2);
      expect(card.indexOf(logo)).toBeLessThan(card.indexOf("<h2"));
      expect(card).not.toContain(">WA<");
    }
  });

  it("connected: the number written for reading, the name, what she does and does not, the check", () => {
    const out = draw({ card: NUMBER });
    expect(out).toContain('data-whatsapp-state="connected"');
    // The number is isolated left to right inside the page, grouped as people read it.
    expect(out).toContain(
      '<bdi dir="ltr" class="self-start whitespace-nowrap">+972 50-123-4567</bdi>',
    );
    expect(out).not.toContain("972501234567");
    expect(out).toContain("מספרת דנה");
    expect(out).toContain('data-capabilities="now"');
    for (const text of [
      m.status.connected,
      m.canTitle,
      m.can.text,
      m.can.buttons,
      m.can.lists,
      m.can.booking,
      m.cannotTitle,
      m.notSupported,
      m.cannot.voice,
      m.cannot.after24,
      m.cannot.appReplies,
      m.numberId,
      m.lastCheck,
      m.checkResult.ok,
    ]) {
      expect(out).toContain(esc(text));
    }
    expect(buttons(out)).toEqual([m.check, m.replaceToken, m.disconnect]);
    // What a connected number still needs, said once; the token's field is not there until "replace" is pressed.
    expect(out).toContain(esc(m.stateText.connected));
    expect(out).not.toContain('type="password"');
    expect(dialog.props).toMatchObject({
      open: false,
      tone: "destructive",
      loading: false,
      title: m.dialog.title,
      confirmLabel: m.dialog.confirm,
    });
  });

  it("needs reconnect: says so, offers the reconnect form with the number kept, and the disconnect", () => {
    const out = draw({ card: REFUSED });
    expect(out).toContain('data-whatsapp-state="needs_reconnect"');
    expect(out).toContain(esc(m.status.needs_reconnect));
    expect(out).toContain(esc(m.stateText.needs_reconnect));
    expect(out).toContain(esc(m.checkResult.token_refused));
    expect(out).toContain('data-capabilities="later"');
    expect(buttons(out)).toEqual([m.reconnect, m.disconnect]);
    // The number is fixed (read only, said once, with the reason); only the token is typed.
    const field = /<input\b[^>]*name="phone_number_id"[^>]*>/.exec(out)![0];
    expect(field).toContain('value="104000000000001"');
    expect(field).toContain('readOnly=""');
    expect(out.split("104000000000001")).toHaveLength(2);
    expect(out).toContain(esc(m.form.numberIdFixed));
    expect(out).not.toContain(esc(m.numberId));
  });

  it("not connected: the number is typed (not read only) and the browser's own validation is off", () => {
    const out = draw();
    const field = /<input\b[^>]*name="phone_number_id"[^>]*>/.exec(out)![0];
    expect(field).not.toContain("readOnly");
    expect(/<form\b[^>]*>/.exec(out)![0]).toContain('noValidate=""');
    expect(out).toContain(esc(m.form.numberIdHint));
  });

  // U1: the answer is right under the form's button, before the buttons' row, and an empty row is not drawn.
  it("puts the answer under the form and before the buttons, and draws no empty row", () => {
    const reconnect = draw({ card: REFUSED });
    const form = reconnect.indexOf("</form>");
    const said = reconnect.indexOf('role="status"');
    expect(form).toBeGreaterThan(-1);
    expect(said).toBeGreaterThan(form);
    expect(said).toBeLessThan(reconnect.indexOf(esc(m.disconnect)));
    const bare = draw();
    expect(bare.indexOf('role="status"')).toBeGreaterThan(bare.indexOf("</form>"));
    expect(bare).not.toMatch(/<div class="flex flex-wrap items-center gap-2"><\/div>/);
    expect(draw({ configured: false })).not.toMatch(
      /<div class="flex flex-wrap items-center gap-2"><\/div>/,
    );
  });

  it("an answer takes the focus, except the disconnect's, which has the heading", () => {
    expect(takesFocus({ status: "idle" })).toBe(false);
    expect(takesFocus({ status: "disconnected" })).toBe(false);
    for (const said of [
      { status: "connect", outcome: "token_refused" },
      { status: "connect", outcome: "connected" },
      { status: "checked", code: "ok" },
      { status: "invalid" },
      { status: "error" },
    ] as WhatsappActionState[]) {
      expect(takesFocus(said)).toBe(true);
    }
    // A shown answer can be focused (it is not in the tab order).
    const shown = html(
      locale,
      <WhatsappResult said={{ status: "connect", outcome: "token_refused" }} />,
    );
    expect(shown).toMatch(/<p role="alert" tabindex="-1"/);
  });

  it("writes the name and the number on separate lines: no separator to leave dangling", () => {
    const out = draw({ card: NUMBER });
    expect(/data-number[^>]*>.*?<\/p>/s.exec(out)![0]).not.toContain("·");
  });

  it("not connected: the form with an empty password field, and it posts the locale and the business", () => {
    const out = draw();
    expect(out).toContain('data-whatsapp-state="not_connected"');
    expect(out).toContain(esc(m.stateText.not_connected));
    expect(buttons(out)).toEqual([m.connect]);
    const form = /<form\b.*?<\/form>/s.exec(out)![0];
    // The token: a password field, with no value, which the browser is told not to fill.
    const token = /<input\b[^>]*name="access_token"[^>]*>/.exec(form)![0];
    expect(token).toContain('type="password"');
    expect(token).toContain('autoComplete="new-password"');
    expect(token).not.toContain("value=");
    expect(form).toContain(esc(m.form.tokenHint));
    expect([...form.matchAll(/name="(\w+)" value="([^"]*)"/g)].map((f) => [f[1], f[2]])).toEqual([
      ["locale", locale],
      ["business", ID],
      ["phone_number_id", ""],
    ]);
    expect(out).not.toContain(m.lastCheck);
  });

  it("not set up on this machine: says so, and no form", () => {
    const out = draw({ configured: false });
    expect(out).toContain('data-whatsapp-state="not_set_up"');
    expect(out).toContain(esc(m.status.not_set_up));
    expect(out).toContain(esc(m.stateText.not_set_up));
    expect(buttons(out)).toEqual([]);
    expect(out).not.toContain("<form");
    // A number made elsewhere can still be disconnected; nothing that needs Meta is offered.
    expect(buttons(draw({ configured: false, card: NUMBER }))).toEqual([m.disconnect]);
    expect(draw({ configured: false, card: REFUSED })).not.toContain('type="password"');
  });

  // The screen gives `manage` to the owner and an administrator only (`canEdit`); an operator and a viewer get false.
  it("someone who may not manage reads the card: no form, no button", () => {
    for (const card of [null, NUMBER, REFUSED]) {
      const out = draw({ card, manage: false });
      expect(buttons(out)).toEqual([]);
      expect(out).not.toContain("<form");
      expect(out).not.toContain('type="password"');
      expect(out).toContain(esc(m.readOnly));
    }
    // Told the fact, not asked to connect.
    const out = draw({ manage: false });
    expect(out).toContain(esc(m.stateText.not_connected_read));
    expect(out).not.toContain(esc(m.stateText.not_connected));
  });

  it("never checked, and a number Meta gave no name or display number for", () => {
    const out = draw({
      card: { ...NUMBER, last_checked_at: null, last_check_code: null, verified_name: null },
    });
    expect(out).toContain(esc(m.neverChecked));
    const bare = draw({
      card: { ...NUMBER, display_phone_number: null, verified_name: null },
    });
    expect(bare).toMatch(/data-number[^>]*><bdi dir="ltr">104000000000001<\/bdi>/);
  });

  it("while a connect runs: the form and every button are off", () => {
    actions.pending = [true, false, false];
    const out = draw({ card: REFUSED });
    for (const tag of [...out.matchAll(/<(?:button|input)\b[^>]*>/g)].map((b) => b[0])) {
      if (tag.includes('type="hidden"')) continue;
      expect(tag).toContain('disabled=""');
    }
  });

  it("while the disconnect runs: the dialog is busy and nothing else can start", () => {
    actions.pending = [false, false, true];
    const out = draw({ card: NUMBER });
    expect(dialog.props).toMatchObject({ loading: true });
    const tags = [...out.matchAll(/<button\b[^>]*>/g)].map((b) => b[0]);
    expect(tags).toHaveLength(3);
    for (const tag of tags) expect(tag).toContain('disabled=""');
  });

  // A failure is an alert, read at once; a success a status. Every outcome and code has its own sentence.
  const GOOD = ["connected", "reconnected"];
  it.each(
    Object.keys(catalogues.en.Integrations.whatsapp.result.connect).map((outcome) => [outcome]),
  )("the connect outcome %s is said in its own words", (outcome) => {
    const said = { status: "connect", outcome } as WhatsappActionState;
    const role = GOOD.includes(outcome) ? "status" : "alert";
    const text = m.result.connect[outcome as keyof typeof m.result.connect];
    const out = html(locale, <WhatsappResult said={said} />);
    expect(out).toMatch(new RegExp(`<p role="${role}"[^>]*data-result="${outcome}"[^>]*>`));
    expect(out).toContain(esc(text));
  });

  it.each(Object.keys(catalogues.en.Integrations.whatsapp.result.checked).map((code) => [code]))(
    "the check code %s is said in its own words",
    (code) => {
      const said = { status: "checked", code } as WhatsappActionState;
      const role = code === "ok" ? "status" : "alert";
      const text = m.result.checked[code as keyof typeof m.result.checked];
      const out = html(locale, <WhatsappResult said={said} />);
      expect(out).toMatch(new RegExp(`<p role="${role}"[^>]*data-result="checked"[^>]*>`));
      expect(out).toContain(esc(text));
    },
  );

  it.each([
    ["disconnected", "status", m.result.disconnected],
    ["invalid", "alert", m.result.invalid],
    ["forbidden", "alert", m.result.forbidden],
    ["gone", "alert", m.result.gone],
    ["unavailable", "alert", m.result.unavailable],
    ["error", "alert", m.result.error],
  ])("the result %s is a %s", (status, role, text) => {
    const out = html(locale, <WhatsappResult said={{ status } as WhatsappActionState} />);
    expect(out).toMatch(
      new RegExp(`<p role="${role}"[^>]*data-result="${status}"[^>]*>${esc(text)}</p>`),
    );
  });

  it("with nothing done, both regions are there and empty", () => {
    expect(html(locale, <WhatsappResult said={{ status: "idle" }} />)).toBe(
      '<p role="status" class="sr-only"></p><p role="alert" class="sr-only"></p>',
    );
  });

  it("the card's own error names it and leaves the page", () => {
    const out = html(locale, <WhatsappLoadError />);
    expect(out).toContain(esc(m.loadError.title));
    expect(out).toContain(esc(m.loadError.text));
  });
});

describe("the catalogues", () => {
  it("say the same things in both languages for every outcome and code", () => {
    const keys = (value: object): string[] =>
      Object.entries(value).flatMap(([k, v]) =>
        typeof v === "object" ? keys(v).map((rest) => `${k}.${rest}`) : [k],
      );
    expect(keys(catalogues.he.Integrations.whatsapp)).toEqual(
      keys(catalogues.en.Integrations.whatsapp),
    );
  });
});
