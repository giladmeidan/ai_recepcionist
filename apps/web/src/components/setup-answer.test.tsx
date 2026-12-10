// The answer panel drawn (T225 criterion 7, 8): each kind is a `fieldset` named by the question, with native
// controls only, 44 px targets, times and numbers left to right, the model's words as text. The app has no DOM test
// environment, so what the keyboard does is proved on the pure parts (`setup/panels.test.ts`: the arrow keys, the
// fields, the sentences) and here by what is drawn: a control a keyboard cannot reach would be a `div` with a click
// handler, and there is none; e2e (`tests/e2e/setup-panels.spec.ts`) presses the keys in a real browser.
import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html } from "../test-support/businesses";
import type { PanelView } from "../setup/view";
import { SetupAnswer } from "./setup-answer";

const noop = vi.fn();
const draw = (
  locale: "he" | "en",
  requirement: string,
  panel: PanelView,
  over: { hidden?: boolean } = {},
) =>
  html(
    locale,
    <SetupAnswer
      requirement={requirement}
      panel={panel}
      legend="מה שעות הפתיחה שלכם?"
      hidden={over.hidden ?? false}
      onSend={noop}
      onFree={noop}
    />,
  );

const tags = (out: string, tag: string) =>
  [...out.matchAll(new RegExp(`<${tag}\\b([^>]*)>`, "g"))].map((m) => m[1]!);

const week: PanelView = {
  kind: "week",
  options: [],
  extra_options: [],
  week: [
    { weekday: 0, state: "open", opens_at: "09:00:00", closes_at: "19:00:00" },
    { weekday: 6, state: "closed" },
  ],
};
const services: PanelView = {
  kind: "services",
  options: [],
  extra_options: [],
  services: [{ name: "תספורת נשים" }, { name: "פן" }],
};
const yesNo: PanelView = {
  kind: "choice",
  options: [{ id: "yes" }, { id: "no" }],
  extra_options: [],
};
const deposit: PanelView = {
  kind: "choice_detail",
  options: [{ id: "none" }, { id: "some", detail: "shekels" }],
  extra_options: [],
};
const payment: PanelView = {
  kind: "multi",
  options: ["cash", "credit", "bit", "paybox", "transfer"].map((id) => ({ id })),
  extra_options: ["אשראי", "צ׳קים"],
};

describe.each(["he", "en"] as const)("the answer panel, in %s", (locale) => {
  const m = catalogues[locale];

  it.each([
    ["week", "hours.sunday", week],
    ["services", "services.any", services],
    ["choice", "policies.walk_ins", yesNo],
    ["choice_detail", "policies.deposit", deposit],
    ["multi", "policies.payment_methods", payment],
  ] as const)(
    "%s is a fieldset named by the question, with native controls and a way to type",
    (kind, requirement, panel) => {
      const out = draw(locale, requirement, panel);
      expect(out).toMatch(/^<form\b/);
      expect(out).toContain(`data-kind="${kind}"`);
      expect(out).toMatch(
        /<fieldset\b[^>]*>\s*<legend class="sr-only">מה שעות הפתיחה שלכם\?<\/legend>/,
      );
      // No control is a stand-in for a button: nothing here takes a click without being focusable by itself. The one
      // role is the radio of a choice with a field (a native button with the radio role, in a radio group).
      expect(out).not.toMatch(/role="(button|checkbox|switch)"/);
      expect(out.includes('role="radio"')).toBe(kind === "choice_detail");
      expect(out).not.toMatch(/<(div|span|li)\b[^>]*tabindex="0"/);
      // "Or type your own…" is a button that does not submit.
      expect(out).toMatch(
        new RegExp(`<button[^>]*type="button"[^>]*>${esc(m.Setup.answer.free)}</button>`),
      );
      // Not a panel for the model's text to be a control: nothing is drawn as markup from the data.
      expect(out).not.toContain("&lt;");
    },
  );

  it("waits, hidden, while the owner types", () => {
    expect(draw(locale, "policies.walk_ins", yesNo, { hidden: true })).toMatch(/^<form hidden=""/);
    expect(draw(locale, "policies.walk_ins", yesNo)).not.toMatch(/^<form hidden/);
  });

  it("a choice: one button an option, 44 px, the first in the tab order, the rest reached by the arrow keys", () => {
    const out = draw(locale, "policies.walk_ins", yesNo);
    const options = [...out.matchAll(/<button([^>]*)>([^<]*)<\/button>/g)].filter(
      (b) => b[2] !== m.Setup.answer.free,
    );
    expect(options.map((b) => b[2])).toEqual([
      m.Catalog.policies.walk_ins.panel.yes.label,
      m.Catalog.policies.walk_ins.panel.no.label,
    ]);
    for (const [, attrs] of options) {
      expect(attrs).toContain('type="button"');
      expect(attrs).toContain("min-h-11");
    }
    // A tap answers, so every button is in the tab order; the arrow keys are a bonus (review UX4).
    for (const [, attrs] of options) expect(attrs).not.toContain("tabindex");
    expect(out).not.toContain("radiogroup");
    // The first tap answers: there is no confirm button.
    expect(out).not.toContain(esc(m.Setup.answer.confirm));
  });

  it("a deposit: the option with a field opens it only when picked, so the form starts with no field", () => {
    const out = draw(locale, "policies.deposit", deposit);
    expect(out).toContain(m.Catalog.policies.deposit.panel.none.label);
    expect(out).toContain(m.Catalog.policies.deposit.panel.some.label);
    expect(out).not.toContain("<input");
    expect(out).not.toContain(esc(m.Setup.answer.confirm));
  });

  it("a choice with a field is a radio group of radios: one tab stop, the arrow keys inside (review UX4)", () => {
    const out = draw(locale, "policies.deposit", deposit);
    expect(out).toContain(`role="radiogroup" aria-label="מה שעות הפתיחה שלכם?"`);
    const radios = [...out.matchAll(/<button([^>]*role="radio"[^>]*)>/g)].map((b) => b[1]!);
    expect(radios).toHaveLength(2);
    for (const attrs of radios) expect(attrs).toContain('aria-checked="false"');
    expect(radios[0]).toContain('tabindex="0"');
    expect(radios[1]).toContain('tabindex="-1"');
    expect(out).not.toContain("aria-pressed");
  });

  it("scrolls clear of the composer: the panel and what it scrolls to keep a margin", () => {
    const out = draw(locale, "policies.deposit", deposit);
    expect(out).toMatch(/^<form class="scroll-mt-24"/);
    expect(out).toMatch(/<fieldset[^>]*class="[^"]*\*\*:scroll-mb-40/);
    expect(out).toMatch(/<div role="alert"[^>]*class="scroll-mb-40 /);
  });

  it("the week: seven named rows from the Brain, times left to right in 15-minute steps", () => {
    const out = draw(locale, "hours.sunday", week);
    expect([...out.matchAll(/role="group"/g)]).toHaveLength(7);
    // One grid for the week (the columns agree in every row, Sunday's too), capped on a desktop (review UX6).
    expect(out).toContain("max-w-xl");
    expect([...out.matchAll(/grid-cols-subgrid/g)]).toHaveLength(7);
    for (let day = 0; day < 7; day++)
      expect(out).toContain(m.Setup.answer.week.day[String(day) as "0"]);
    // Sunday is open (09:00 and 19:00 from the Brain); the other days have no time fields yet.
    const times = tags(out, "input");
    expect(times).toHaveLength(2);
    for (const attrs of times) {
      expect(attrs).toContain('type="time"');
      expect(attrs).toContain('step="900"');
      expect(attrs).toContain('dir="ltr"');
    }
    expect(out).toContain('value="09:00"');
    expect(out).toContain('value="19:00"');
    // "Same as Sunday" on six days; every select has the day as its name; confirm is the form's submit.
    expect([...out.matchAll(new RegExp(esc(m.Setup.answer.week.same), "g"))]).toHaveLength(6);
    expect(tags(out, "select")).toHaveLength(7);
    for (const attrs of tags(out, "select")) expect(attrs).toContain("aria-labelledby=");
    expect(out).toMatch(
      new RegExp(`<button[^>]*type="submit"[^>]*>${esc(m.Setup.answer.confirm)}</button>`),
    );
  });

  it("the services: the Brain's names as text, numbers left to right, one add button", () => {
    const out = draw(locale, "services.prices", services);
    expect(out).toContain('<p id="');
    expect(out).toMatch(/dir="auto"[^>]*>תספורת נשים<\/p>/);
    const inputs = tags(out, "input");
    // A price for each of the two rows; no minutes in the prices' panel and no name to type.
    expect(inputs).toHaveLength(2);
    for (const attrs of inputs) {
      expect(attrs).toContain('dir="ltr"');
      expect(attrs).toContain('inputMode="numeric"');
    }
    expect(out).not.toContain(esc(m.Setup.answer.services.add));
    // "any" has the name field (60 characters at most), both numbers, and the add button.
    const any = draw(locale, "services.any", { ...services, services: [{ name: null }] });
    expect(any).toContain('maxLength="60"');
    expect(tags(any, "input")).toHaveLength(3);
    expect(any).toContain(esc(m.Setup.answer.services.add));
  });

  it("six rows: no add button, the limit is said", () => {
    const six: PanelView = {
      ...services,
      services: Array.from({ length: 6 }, () => ({ name: null })),
    };
    const out = draw(locale, "services.any", six);
    expect(out).not.toContain(esc(m.Setup.answer.services.add));
    expect(out).toContain(esc(m.Setup.answer.services.max));
  });

  it("payment methods: the catalog's toggles, then the model's extras as text, never one the catalog has", () => {
    const out = draw(locale, "policies.payment_methods", payment);
    // "אשראי" is the catalog's own option in Hebrew (not drawn a second time as an extra); in English it is a name
    // the catalog does not have.
    const drawn = locale === "he" ? 6 : 7;
    expect(tags(out, "input").filter((attrs) => attrs.includes('type="checkbox"'))).toHaveLength(
      drawn,
    );
    expect(out).toContain('<span dir="auto" class="wrap-anywhere">צ׳קים</span>');
    expect(out.includes('<span dir="auto" class="wrap-anywhere">אשראי</span>')).toBe(
      locale === "en",
    );
    expect(out).toContain(esc(m.Setup.answer.confirm));
  });
});

describe("an extra the model wrote is text, whatever it holds", () => {
  it("is escaped, and carries its own direction", () => {
    const out = draw("he", "policies.payment_methods", {
      ...payment,
      extra_options: ["<b>צ׳קים</b>"],
    });
    expect(out).not.toContain("<b>");
    expect(out).toContain('dir="auto"');
  });
});
