// The draft of our diary (T351), rendered to markup in both locales: what an open draft asks and where each value came
// from, what an operator sees, the start and the confirmed views, what a confirm did, and the card on "חיבורים".
// Clicks, focus and the writes are proven in the browser (`tests/e2e/diary-draft.spec.ts`).
import { describe, expect, it, vi } from "vitest";
import file from "../../../../packages/domain-schemas/booking-templates.v1.json";
import type { DraftStatus, DraftView } from "../api/diary-draft";
import { rulesOf, type Rules, type Template } from "../business/diary-settings";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import { entriesOf, NumberEditor, ServicesEditor } from "./diary-draft-item";
import { CalendarChoice } from "./integrations-calendar-choice";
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
// Google's card, beside ours on "חיבורים", has tests of its own.
vi.mock("./integrations-calendar-card", () => ({
  CalendarCard: () => null,
  LaterIcon: () => null,
  UseBand: () => null,
}));
const GOOGLE = {
  businessId: ID,
  timeZone: "Asia/Jerusalem",
  manage: true,
  configured: true,
  card: null,
  notice: null,
};
vi.mock("../business/diary-actions", () => ({ setDiaryModeAction: vi.fn() }));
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
    const declined = { offer: false, allowed: true, state: "declined" as const, draft: null };
    expect(draw({ status: declined, mode: "own" })).not.toContain(esc(m.start.declined));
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

  it("shows a chosen template's rules as the owner's, and keeps the template's label on a length", () => {
    const rules = { ...rulesOf(templates[1]!.rules), template: templates[1]!.id };
    const out = draw({ rules });
    expect(out).not.toContain(esc(m.template.split("{name}")[0]!));
    const card = out.slice(out.indexOf('data-draft="rules"'));
    expect(card).toContain(esc(m.badge.kept));
    expect(card).not.toContain(esc(m.badge.template));
    expect(out).toContain(esc(m.badge.template));
  });

  it("opens the cancel limit in hours, and a person's treatments as unticked boxes", () => {
    const editor = { pending: false, refused: false, onSend: vi.fn(), onCancel: vi.fn() };
    const cancel = entriesOf({ ...VIEW, cancel: { ...VIEW.cancel!, value: 90 } }).find(
      (one) => one.kind === "cancel",
    )!;
    const hours = html(locale, <NumberEditor {...editor} entry={cancel} />);
    expect(hours).toContain(esc(m.editor.cancel));
    expect(hours).toContain('value="1.5"');

    const services = entriesOf(VIEW).find((one) => one.kind === "services")!;
    const boxes = html(
      locale,
      <ServicesEditor {...editor} entry={services} treatments={VIEW.treatments} />,
    );
    expect(boxes.match(/type="checkbox"/g)).toHaveLength(2);
    expect(boxes).not.toContain('checked=""');
    for (const { name } of VIEW.treatments) expect(boxes).toContain(name);
  });

  it("lets a person be left out from each of their open cards", () => {
    const out = draw();
    const check = out.slice(out.indexOf('data-draft="check"'), out.indexOf('data-draft="team"'));
    const leave = filled(m.team.outNamed, { name: "נועה" });
    expect(check.split(`aria-label="${leave}"`)).toHaveLength(3);
  });

  it("lets every button wrap its words", () => {
    const confirmed = { ...VIEW, state: "confirmed" as const, open_items: [] };
    const pages = [
      draw(),
      draw({ status: { offer: false, allowed: true, state: null, draft: null } }),
      draw({ status: { ...OPEN, state: "confirmed", draft: confirmed } }),
      html(locale, <OfferCard businessId={ID} />),
      html(locale, <CalendarChoice businessId={ID} mode="google" draft={null} google={GOOGLE} />),
    ];
    // The delete question is the kit's dialog, with one-word buttons.
    const buttons = pages.flatMap(
      (page) =>
        page
          .replace(/<dialog.*?<\/dialog>/s, "")
          .match(/<button[^>]*>|<a [^>]*rounded-lg[^>]*>/g) ?? [],
    );
    expect(buttons.length).toBeGreaterThan(8);
    expect(buttons.filter((tag) => !tag.includes("whitespace-normal"))).toEqual([]);
  });

  it("says on connections whether there is no draft, one waiting, or a confirmed one", () => {
    const mode = catalogues[locale].Diary.mode;
    const link = (status: DraftStatus | null) =>
      html(locale, <CalendarChoice businessId={ID} mode="google" draft={status} google={GOOGLE} />);
    const none = { offer: false, allowed: true, state: null, draft: null } as DraftStatus;
    expect(link(null)).toContain(esc(mode.draft));
    expect(link(none)).toContain(esc(mode.draft));
    const waiting = link(OPEN);
    expect(waiting).toContain("3");
    expect(waiting).not.toContain(esc(mode.draft));
    expect(link({ ...OPEN, draft: { ...VIEW, open_items: [] } })).toContain(esc(mode.draftReady));
    const done = { ...VIEW, state: "confirmed" as const, open_items: [] };
    expect(link({ ...OPEN, state: "confirmed", draft: done })).toContain(esc(mode.draftDone));
  });

  it("says why a checked item came back: what it stood beside has changed", () => {
    const [person, there] = VIEW.people;
    const hours = { ...person!.hours!, source: "owner" as const, words: null, to_check: true };
    const notes = "מעכשיו רק ביום א׳.";
    const out = draw({
      status: {
        ...OPEN,
        draft: { ...VIEW, people: [{ ...person!, notes, hours }, there!] },
      },
    });
    const card = out.slice(out.indexOf(`data-open-item="hours:${PERSON}"`));
    const own = card.slice(0, card.indexOf("</li>"));
    expect(own).toContain(esc(m.words.changed));
    expect(own).toContain(`<bdi>${notes}</bdi>`);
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
