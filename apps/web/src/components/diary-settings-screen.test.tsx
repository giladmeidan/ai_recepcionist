// "הגדרת התורים" (T350), rendered to markup in both locales: the cards, the form for each role, what a review says and
// ticks, and the words of a partly saved apply. Clicks and the save are proven in the browser
// (`tests/e2e/diary-settings.spec.ts`).
import { describe, expect, it, vi } from "vitest";
import file from "../../../../packages/domain-schemas/booking-templates.v1.json";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import { draftOfRules, rulesOf, type Rules, type Template } from "../business/diary-settings";
import { BookingPreview } from "./diary-settings-preview";
import { TemplateReview } from "./diary-settings-review";
import { AppliedNote, DiarySettingsScreen } from "./diary-settings-screen";

vi.mock("../business/diary-settings-actions", () => ({
  applyTemplateAction: vi.fn(),
  saveRulesAction: vi.fn(),
}));

const templates = file.templates.map((template) => ({
  ...template,
  rules: { ...template.rules, template: null },
})) as unknown as Template[];
const DEFAULTS: Rules = {
  template: null,
  min_notice_minutes: 120,
  horizon_days: 30,
  gap_minutes: 0,
  step_minutes: 15,
  cancel_until_minutes: 1440,
  customer_picks_staff: true,
  approval: "never",
  questions: [],
};
const HAIR: Rules = { ...rulesOf(templates[0]!.rules), template: "hair_salon" };
const SERVICES = [
  { id: "11111111-1111-4111-8111-111111111111", name: "תספורת אישה", duration: null },
];

describe.each(["he", "en"] as const)("the booking settings in %s", (locale) => {
  const m = catalogues[locale].Diary.setup;
  const draw = (over: Partial<React.ComponentProps<typeof DiarySettingsScreen>> = {}) =>
    html(
      locale,
      <DiarySettingsScreen
        businessId={ID}
        manage
        category="hair_salon"
        settings={DEFAULTS}
        templates={templates}
        defaults={DEFAULTS}
        services={SERVICES}
        {...over}
      />,
    );

  it("offers the four templates, marks the one that fits, and a way without one", () => {
    const out = draw();
    const cards = [...out.matchAll(/data-template="([a-z_]+)"/g)].map((one) => one[1]);
    expect(cards).toEqual(["hair_salon", "barbershop", "nail_studio", "cosmetics"]);
    expect(out.split(esc(m.cards.fits))).toHaveLength(2);
    expect(out).toContain(esc(m.cards.without));
    // Each card says the template's own question, and the example chat a treatment of the business.
    expect(out).toContain("מה אורך השיער?");
    expect(out).not.toContain("<form");
  });

  it("shows the form, with the note about health, once a template is chosen or a rule changed", () => {
    for (const settings of [HAIR, { ...DEFAULTS, gap_minutes: 5 }]) {
      const out = draw({ settings });
      expect(out).not.toContain("data-template=");
      expect(out).toContain(esc(m.form.health));
      expect(out).toContain(esc(m.form.save));
      expect(out).toContain("data-preview");
      expect(out).toContain(`<bdi>${SERVICES[0]!.name}</bdi>`);
    }
    expect(draw({ settings: HAIR })).toContain(esc(m.form.change));
  });

  // T394: a card of its own, above the rules; before any template, after them. None on Google.
  it("has the waiting list's switch with our own diary only", () => {
    const w = catalogues[locale].Diary.waitlist.switch;
    expect(draw()).not.toContain("data-waitlist-switch");
    expect(draw({ waitlist: false })).toContain('data-waitlist-switch="off"');
    const on = draw({ waitlist: true, settings: HAIR });
    expect(on.indexOf('data-waitlist-switch="on"')).toBeGreaterThan(0);
    expect(on.indexOf("data-waitlist-switch")).toBeLessThan(on.indexOf("data-preview"));
    for (const line of [w.adds, w.message]) expect(on).toContain(esc(line));
    expect(on).toContain(`/businesses/${ID}/diary/waitlist"`);
    const reader = draw({ waitlist: true, settings: HAIR, manage: false });
    expect(/<input[^>]*role="switch"[^>]*>/.exec(reader)![0]).toContain("disabled");
  });

  it("gives an operator and a viewer the form to read and nothing to press", () => {
    const out = draw({ manage: false });
    expect(out).toContain(esc(m.readOnly));
    expect(out).toMatch(/<fieldset disabled=""/);
    expect(out).not.toContain("<button");
    expect(out).not.toContain("data-template=");
  });

  it("offers in the example no day earlier than the notice allows", () => {
    const offer = (hours: number) =>
      html(
        locale,
        <BookingPreview
          draft={draftOfRules({ ...DEFAULTS, min_notice_minutes: hours * 60 })}
          service={null}
        />,
      );
    const inTwoDays = locale === "he" ? "בעוד יומיים" : "in 2 days";
    for (const [hours, when] of [
      [0, m.preview.today],
      [2, m.preview.tomorrow],
      [23, m.preview.tomorrow],
      [24, m.preview.tomorrow],
      [47, inTwoDays],
      [48, inTwoDays],
    ] as const) {
      expect(offer(hours), `${hours} hours`).toContain(
        esc(m.preview.offer.replace("{when}", when)),
      );
    }
  });

  it("promises no held time where the salon approves: the receptionist takes a message", () => {
    const example = (approval: Rules["approval"]) =>
      html(
        locale,
        <BookingPreview draft={draftOfRules({ ...DEFAULTS, approval })} service={null} />,
      );
    const offer = esc(m.preview.offer.split("{when}")[1]!);
    for (const [approval, said] of [
      ["always", m.preview.messageAlways],
      ["first_visit", m.preview.messageFirst],
    ] as const) {
      const out = example(approval);
      expect(out).toContain(esc(said));
      expect(out).toContain(esc(m.preview.noted));
      // No time is offered or booked in it.
      expect(out).not.toContain(offer);
      expect(out).not.toContain(esc(m.preview.booked));
    }
    // Where every booking is approved there is nothing of hers to cancel; a returning customer of "first visit" has,
    // so the example and its limit stay.
    const until = esc(m.preview.cancelUntil.split("{span}")[0]!);
    expect(example("always")).not.toContain(esc(m.preview.cancelAsk));
    expect(example("first_visit")).toContain(esc(m.preview.cancelAsk));
    expect(example("first_visit")).toContain(until);
    // What holds for nobody is not said; a returning customer of "first visit" still books.
    expect(example("always")).not.toContain("data-preview-limits");
    expect(example("first_visit")).toContain("data-preview-limits");
    const never = example("never");
    expect(never).toContain(esc(m.preview.booked));
    expect(never).toContain(esc(m.preview.cancelAsk));
    expect(never).not.toContain(esc(m.preview.noted));
  });

  const review = (settings: Rules) =>
    html(
      locale,
      <TemplateReview
        businessId={ID}
        template={templates[0]!}
        settings={settings}
        templates={templates}
        defaults={DEFAULTS}
        services={SERVICES}
        onBack={() => {}}
        onApplied={() => {}}
      />,
    );

  it("reviews old and new, what stays, and a suggested length that is ticked and can be edited", () => {
    const out = review({ ...DEFAULTS, horizon_days: 45 });
    expect(out).toMatch(/data-review="changes".*data-rule="questions"/s);
    expect(out).toMatch(/data-review="kept".*data-rule="horizon_days"/s);
    // What the template would have said for the rule that stays.
    const offered = locale === "he" ? "30 ימים" : "30 days";
    expect(out.slice(out.indexOf('data-review="kept"'))).toContain(offered);
    expect(out).toMatch(/type="checkbox"[^>]*checked=""/);
    expect(out).toMatch(new RegExp(`name="length-${SERVICES[0]!.id}"[^>]*value="60"`));
    expect(out).not.toMatch(/<button[^>]*type="submit"[^>]*disabled/);
    // The name goes along, to say which one if the treatment is deleted before the confirm.
    expect(out).toMatch(
      new RegExp(`name="name-${SERVICES[0]!.id}"[^>]*value="${SERVICES[0]!.name}"`),
    );
  });

  it("starts the same template again with nothing ticked and nothing to confirm", () => {
    const out = review(HAIR);
    expect(out).not.toMatch(/type="checkbox"[^>]*checked=""/);
    expect(out).toContain(esc(m.review.nothing));
    expect(out).toMatch(/<button[^>]*disabled=""[^>]*>/);
  });

  it("says exactly what a partly saved apply saved and did not", () => {
    const out = html(
      locale,
      <AppliedNote
        applied={{
          status: "applied",
          template: "hair_salon",
          changes: [{ key: "min_notice_minutes", from: 120, to: 60 }],
          saved: [{ name: "פן", minutes: 30 }],
          failed: [{ name: "גוונים", why: "too_many" }],
          skipped: [],
        }}
      />,
    );
    expect(out).toContain(esc(m.applied.partly));
    expect(out).toContain(esc(m.rules.min_notice_minutes));
    expect(out).toMatch(/data-lengths="saved".*פן.*data-lengths="failed".*גוונים/s);
    expect(out).toContain(esc(m.applied.why.too_many));
  });

  it("says a treatment is gone, and does not send the owner to pick it again", () => {
    const out = html(
      locale,
      <AppliedNote
        applied={{
          status: "applied",
          template: "hair_salon",
          changes: [],
          saved: [],
          failed: [{ name: "גוונים", why: "gone" }],
          skipped: [],
        }}
      />,
    );
    expect(out).toContain(esc(m.applied.partly));
    expect(out).toContain(esc(m.applied.why.gone ?? "no words for gone"));
    expect(out).not.toContain(esc(m.applied.retry));
  });
});
