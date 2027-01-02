// The gift's page (T373), rendered to markup in both locales: what each role gets, on and off, the plain terms with
// the replay, little data, the AI's card and the Google note. Presses, the dialog and the focus are proven in the
// browser (`tests/e2e/diary-gift.spec.ts`).
import { describe, expect, it, vi } from "vitest";
import type { GiftRuleView, GiftTermsView } from "../api/diary-gift";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import { AiSuggestion, DiaryGiftGoogle, DiaryGiftScreen } from "./diary-gift-screen";

vi.mock("../business/diary-gift-actions", () => ({ saveGiftAction: vi.fn() }));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ refresh: vi.fn() }),
}));

const OFF: GiftRuleView = { visits: null, gift: null, on: false, since: null, in_the_middle: 0 };
const ON: GiftRuleView = {
  visits: 4,
  gift: "חפיפה קטנה",
  on: true,
  since: "2027-01-05",
  in_the_middle: 3,
};
const TERMS: GiftTermsView = {
  suggested: 5,
  little_data: false,
  under_a_year: false,
  gap_days: 35,
  returning: 40,
  recent_visits: 240,
  replay: [3, 4, 5, 6, 7, 8, 9, 10].map((visits) => ({ visits, gifts: 100 - visits * 10 })),
};
const LITTLE: GiftTermsView = { ...TERMS, little_data: true, gap_days: null, returning: 2 };

const checked = (out: string) =>
  [...out.matchAll(/<input\b[^>]*type="radio"[^>]*>/g)]
    .filter((one) => one[0].includes('checked=""'))
    .map((one) => /value="(\d+)"/.exec(one[0])![1]);
// Not the dialog: it is in the page, closed.
const button = (out: string, label: string) =>
  out.replace(/<dialog\b.*?<\/dialog>/gs, "").includes(`>${esc(label)}</button>`);

describe.each(["he", "en"] as const)("the gift's page in %s", (locale) => {
  const m = catalogues[locale].Diary.gift;
  const draw = (over: Partial<React.ComponentProps<typeof DiaryGiftScreen>> = {}) =>
    html(locale, <DiaryGiftScreen businessId={ID} manage rule={OFF} terms={TERMS} {...over} />);

  it("offers 3 to 10 visits, the suggested one chosen, and turns on with one button", () => {
    const out = draw();
    expect([...out.matchAll(/type="radio"[^>]*value="(\d+)"/g)].map((one) => one[1])).toEqual([
      "3",
      "4",
      "5",
      "6",
      "7",
      "8",
      "9",
      "10",
    ]);
    expect(checked(out)).toEqual(["5"]);
    expect(out).toContain(esc(m.off));
    expect(out).toContain(esc(m.offNote));
    expect([button(out, m.enable), button(out, m.save), button(out, m.disable)]).toEqual([
      true,
      false,
      false,
    ]);
    expect(out).toContain(`maxLength="60"`);
    for (const line of Object.values(m.how)) expect(out).toContain(esc(line));
  });

  it("shows the stored gift while on, with save and turn off", () => {
    const out = draw({ rule: ON });
    expect(checked(out)).toEqual(["4"]);
    expect(out).toContain(`value="${ON.gift}"`);
    expect(out).toContain(esc(m.on.split("{")[0]!));
    expect(out).toContain("2027");
    expect([button(out, m.enable), button(out, m.save), button(out, m.disable)]).toEqual([
      false,
      true,
      true,
    ]);
    // Nothing is said of the customers in the middle until the number is changed, or it is turned off.
    expect(out.replace(/<dialog\b.*?<\/dialog>/gs, "")).not.toContain("data-middle");
    // The question before turning off says how many, and that on again starts from zero.
    const dialog = /<dialog\b.*?<\/dialog>/s.exec(out)![0];
    expect(dialog).toContain(esc(m.leave.title));
    expect(dialog).toContain(esc(m.leave.text));
    expect(dialog).toContain("3");
    // Nothing was typed over it, so nothing is said to be dropped.
    expect(dialog).not.toContain(esc(m.leave.dropped));
  });

  it("says the plain terms for the chosen number, from the replay", () => {
    const out = draw({ rule: ON }).replaceAll(/<\/?b\b[^>]*>/g, "");
    expect(out).toContain(esc(m.suggestion.title.replace("{count}", "5")));
    // 4 visits chosen: 60 gifts of the replay, over the 240 visits.
    expect(out).toMatch(locale === "he" ? /60 מתנות.*240 ביקורים/ : /60 gifts over 240 visits/);
    expect(out).toContain(esc(m.suggestion.title.split("{")[0]!));
    expect(out).not.toContain(esc(m.suggestion.underAYear));
    expect(draw({ terms: { ...TERMS, under_a_year: true } })).toContain(
      esc(m.suggestion.underAYear),
    );
  });

  it("has one sentence and no AI button with little data", () => {
    const out = draw({ terms: LITTLE });
    expect(out).toContain(esc(m.suggestion.littleTitle));
    expect(out).toContain(esc(m.suggestion.littleText.replace("{count}", "5")));
    expect(button(out, m.ai.ask)).toBe(false);
    expect(button(draw(), m.ai.ask)).toBe(true);
    expect(checked(out)).toEqual(["5"]);
  });

  it("says where it started from only when nothing is stored", () => {
    // The neutral sentence is the tail of the other one: each is looked for as a whole paragraph.
    const neutral = `>${esc(m.suggestion.littleStored)}</p>`;
    const started = `>${esc(m.suggestion.littleText.replace("{count}", "5"))}</p>`;
    const stored = draw({ terms: LITTLE, rule: ON });
    expect([stored.includes(neutral), stored.includes(started)]).toEqual([true, false]);
    const fresh = draw({ terms: LITTLE });
    expect([fresh.includes(neutral), fresh.includes(started)]).toEqual([false, true]);
    // A reader of a gift never set sees no number chosen, so none is said to be.
    expect(draw({ terms: LITTLE, manage: false })).toContain(neutral);
  });

  it("keeps the form when only the terms did not load, and says so in their box", () => {
    const out = draw({ terms: null, rule: ON });
    expect(out).toContain(`data-terms="failed"`);
    expect(out).toContain(esc(m.suggestion.loadError));
    expect(checked(out)).toEqual(["4"]);
    expect([button(out, m.save), button(out, m.disable), button(out, m.ai.ask)]).toEqual([
      true,
      true,
      false,
    ]);
    // Never set, and no number to suggest: none is chosen.
    expect(checked(draw({ terms: null }))).toEqual([]);
  });

  it("gives an operator and a viewer the page to read and nothing to press", () => {
    const out = draw({ manage: false, rule: ON });
    expect(out).toContain(esc(m.readOnly));
    expect(out).toMatch(/<fieldset disabled=""/);
    for (const label of [m.enable, m.save, m.disable, m.ai.ask]) {
      expect(button(out, label), label).toBe(false);
    }
    expect(out).not.toContain("<dialog");
    // The numbers look read, not pressed, and no advice to change them.
    expect(out).toContain("data-read-only-visits");
    expect(out).not.toContain("cursor-pointer");
    expect(out).not.toContain(esc(m.giftHint));
    expect(out).not.toContain(esc(m.giftPlaceholder));
    expect(draw({ rule: ON })).toContain(esc(m.giftHint));
    expect(draw({ rule: ON })).not.toContain("data-read-only-visits");
    // Never set: no number looks chosen.
    expect(checked(draw({ manage: false }))).toEqual([]);
  });

  it("shows the AI's suggestion as text, with use and no", () => {
    const out = html(
      locale,
      <AiSuggestion
        suggestion={{ visits: 6, gift: "דוגמית <קרם>" }}
        terms={TERMS}
        onUse={vi.fn()}
        onDrop={vi.fn()}
      />,
    );
    expect(out).toContain(esc(m.ai.title.replace("{count}", "6")));
    expect(out).toContain(`<bdi>${esc("דוגמית <קרם>")}</bdi>`);
    // Its number is explained as the plain one is, from the diary: 35 days are 5 weeks, 6 visits are about 7 months
    // and 40 gifts of the replay over the 240 visits.
    const said = out.replaceAll(/<\/?b\b[^>]*>/g, "");
    expect(said).toMatch(locale === "he" ? /בערך כל 5 שבועות/ : /every 5 weeks/);
    expect(said).toMatch(locale === "he" ? /עם 6 ביקורים.*כ-7 חודשים/ : /6 visits.*7 months/);
    expect(said).toMatch(locale === "he" ? /40 מתנות.*240 ביקורים/ : /40 gifts over 240 visits/);
    expect([button(out, m.ai.use), button(out, m.ai.drop)]).toEqual([true, true]);
    expect(out).toContain(esc(m.ai.note));
  });

  it("says on Google that there is no gift, and offers nothing", () => {
    const out = html(locale, <DiaryGiftGoogle />);
    expect(out).toContain(esc(m.google));
    expect(out).not.toContain("<button");
    expect(out).not.toContain("<input");
  });
});
