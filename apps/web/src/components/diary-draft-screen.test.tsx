// The draft of our diary (T351), rendered to markup in both locales: what an open draft asks and where each value came
// from, what an operator sees, the start and the confirmed views, what a confirm did, and the card on "חיבורים".
// Clicks, focus and the writes are proven in the browser (`tests/e2e/diary-draft.spec.ts`).
import { describe, expect, it, vi } from "vitest";
import file from "../../../../packages/domain-schemas/booking-templates.v1.json";
import type { DraftStatus, DraftView } from "../api/diary-draft";
import { rulesOf, type Rules, type Template } from "../business/diary-settings";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import { entriesOf } from "./diary-draft-item";
import { OfferCard } from "./diary-draft-offer";
import { DraftResult } from "./diary-draft-result";
import { DiaryDraftScreen } from "./diary-draft-screen";

vi.mock("../business/diary-draft-actions", () => ({
  answerDraftAction: vi.fn(),
  confirmDraftAction: vi.fn(),
  declineDraftAction: vi.fn(),
  discardDraftAction: vi.fn(),
  makeDraftAction: vi.fn(),
  readDraftOfferAction: vi.fn(),
  setDraftPersonAction: vi.fn(),
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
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

const PERSON = "11111111-1111-4111-8111-111111111111";
const THERE = "22222222-2222-4222-8222-222222222222";
const CUT = "33333333-3333-4333-8333-333333333333";
const PAN = "44444444-4444-4444-8444-444444444444";
const WORDS = "עובדת ב׳, ד׳ ו-ה׳.";

const VIEW: DraftView = {
  state: "open",
  template: "hair_salon",
  reading: "done",
  people: [
    {
      employee_id: PERSON,
      name: "נועה",
      role: null,
      specialties: null,
      notes: WORDS,
      already_there: false,
      included: true,
      hours: {
        id: `hours:${PERSON}`,
        source: "read",
        words: WORDS,
        to_check: true,
        value: [1, 3, 4].map((weekday) => ({
          weekday,
          starts_at: null,
          ends_at: null,
          part_of_day: false,
        })),
      },
      services: {
        id: `services:${PERSON}`,
        source: null,
        words: null,
        to_check: true,
        value: [],
      },
    },
    {
      employee_id: THERE,
      name: "שירן",
      role: null,
      specialties: null,
      notes: null,
      already_there: true,
      included: true,
      hours: null,
      services: null,
    },
  ],
  treatments: [
    { service_id: CUT, name: "תספורת אישה", duration_minutes: null },
    { service_id: PAN, name: "פן", duration_minutes: 45 },
  ],
  cancel: {
    id: "cancel",
    source: "read",
    words: "ביטול עד 24 שעות לפני.",
    to_check: true,
    value: 1440,
    statement: "ביטול עד 24 שעות לפני.",
  },
  lengths: [
    {
      id: `length:${CUT}`,
      service_id: CUT,
      source: "template",
      words: null,
      to_check: false,
      value: 60,
    },
  ],
  open_items: [
    { id: `hours:${PERSON}`, kind: "hours" },
    { id: `services:${PERSON}`, kind: "services" },
    { id: "cancel", kind: "cancel" },
  ],
};
const OPEN: DraftStatus = { offer: false, allowed: true, state: "open", draft: VIEW };

const openCards = (out: string) =>
  [...out.matchAll(/data-open-item="([^"]+)"/g)].map((one) => one[1]);

describe.each(["he", "en"] as const)("the draft of our diary in %s", (locale) => {
  const m = catalogues[locale].Diary.draft;
  const draw = (over: Partial<React.ComponentProps<typeof DiaryDraftScreen>> = {}) =>
    html(
      locale,
      <DiaryDraftScreen
        businessId={ID}
        manage
        status={OPEN}
        templates={templates}
        rules={DEFAULTS}
        defaults={DEFAULTS}
        mode="google"
        week={{}}
        {...over}
      />,
    );
  // The words of a message with a name or a label put in it, as the page writes them.
  const filled = (text: string, values: Record<string, string>) =>
    esc(Object.entries(values).reduce((out, [key, value]) => out.replace(`{${key}}`, value), text));

  it("asks what waits, beside the owner's words, and offers 'right' only for a whole value", () => {
    const out = draw();
    expect(openCards(out)).toEqual([`hours:${PERSON}`, `services:${PERSON}`, "cancel"]);
    expect(out).toContain(`<bdi>${WORDS}</bdi>`);
    const named = (action: string, label: keyof typeof m.label) =>
      filled(m.actions.named, {
        action,
        label: m.label[label].replace("{name}", "נועה"),
      });
    // Days with no times and no treatments are not whole; the cancel limit is.
    expect(out).not.toContain(named(m.actions.right, "hours"));
    expect(out).toContain(named(m.actions.complete, "hours"));
    expect(out).toContain(named(m.actions.fill, "services"));
    expect(out).toContain(named(m.actions.right, "cancel"));
    expect(out).toContain(esc(m.words.unread.split("<words>")[0]!));
    expect(out).toContain(esc(m.value.noTimes));
    expect(out).toContain(esc(m.confirm));
    expect(out).toContain(esc(m.discard));
  });

  it("says where each value came from, and shows who the diary has", () => {
    const out = draw();
    expect(out).toContain(esc(m.badge.setup));
    expect(out).toContain(esc(m.badge.template));
    expect(out).toContain(esc(m.badge.toCheck));
    expect(out).toContain('data-person="there"');
    expect(out).toContain(esc(m.team.already));
    expect(out).toContain('data-rule="gap_minutes"');
    // No price anywhere.
    expect(out).not.toContain("₪");
  });

  it("says why nothing was read, and that everything is checked when nothing waits", () => {
    const failed = draw({ status: { ...OPEN, draft: { ...VIEW, reading: "failed" } } });
    expect(failed).toContain(esc(m.reading.failed));
    const done = draw({ status: { ...OPEN, draft: { ...VIEW, open_items: [] } } });
    expect(done).toContain(esc(m.check.none));
    expect(openCards(done)).toEqual([]);
  });

  it("leaves out the items of a person who was left out", () => {
    const left = { ...VIEW.people[0]!, included: false };
    expect(entriesOf({ ...VIEW, people: [left] }).map((one) => one.id)).toEqual([
      "cancel",
      `length:${CUT}`,
    ]);
  });

  it("gives an operator or a viewer a line and nothing to press", () => {
    const out = draw({ manage: false, status: null });
    expect(out).toContain(esc(m.readOnly));
    expect(out).not.toContain("<button");
    expect(out).not.toContain("<a ");
  });

  it("offers to make a draft, after a 'no' or a delete too, and only where it can be switched on", () => {
    for (const state of [null, "declined", "discarded"] as const) {
      const out = draw({ status: { offer: false, allowed: true, state, draft: null } });
      expect(out).toContain(esc(m.start.button));
      if (state) expect(out).toContain(esc(m.start[state]));
    }
    const no = draw({ status: { offer: false, allowed: false, state: null, draft: null } });
    expect(no).toContain(esc(m.notHere));
    expect(no).not.toContain("<button");
  });

  it("links a confirmed draft to the switch, and keeps the lengths still to save", () => {
    const status = {
      ...OPEN,
      state: "confirmed" as const,
      draft: { ...VIEW, state: "confirmed" as const, open_items: [] },
    };
    const out = draw({ status });
    expect(out).toContain(esc(m.done.switch));
    expect(out).toContain(`/businesses/${ID}/integrations`);
    expect(out).toContain(esc(m.done.saveLengths));
    expect(out).not.toContain(esc(m.confirm));
    expect(draw({ status, mode: "own" })).toContain(esc(m.done.on));
  });

  it("says what a confirm added, left as it was, changed and could not save", () => {
    const out = html(
      locale,
      <DraftResult
        rules={rulesOf(templates[0]!.rules)}
        result={{
          added: ["נועה"],
          alreadyThere: ["שירן"],
          rulesChanged: ["gap_minutes", "template"],
          saved: [{ name: "פן", minutes: 30 }],
          failed: [{ name: "תספורת אישה", why: "unavailable" }],
          skipped: [],
        }}
      />,
    );
    expect(out).toContain('data-confirmed="partly"');
    for (const text of ["נועה", "שירן", "פן", "תספורת אישה"]) expect(out).toContain(text);
    expect(out).toContain(esc(catalogues[locale].Diary.setup.rules.gap_minutes));
    expect(out).toContain(esc(catalogues[locale].Diary.setup.applied.why.unavailable));
  });

  it("offers our diary with no price, as a paid extra, with one tap to stay", () => {
    const out = html(locale, <OfferCard businessId={ID} />);
    expect(out).toContain(esc(m.offer.badge));
    expect(out).toContain(esc(m.offer.text));
    expect(out).toContain(esc(m.offer.show));
    expect(out).toContain(esc(m.offer.stay));
    expect(out).not.toContain("₪");
  });
});
