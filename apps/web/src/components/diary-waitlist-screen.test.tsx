// The waiting list's screen (T394), rendered to markup in both locales: the two parts, what each row says and offers, who
// only reads, and why there is no list. Clicks, focus and the dialogs are proven in the browser
// (`tests/e2e/diary-waitlist.spec.ts`).
import { describe, expect, it, vi } from "vitest";
import type { StaffView } from "../api/diary";
import type { WaitlistRow } from "../api/diary-waitlist";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import { WaitlistButtonFace, WaitlistLineFace } from "./diary-waitlist-count";
import { NoWaitlist, WaitlistScreen } from "./diary-waitlist-screen";

vi.mock("../business/diary-waitlist-actions", () => ({
  addToWaitlistAction: vi.fn(),
  markCalledAction: vi.fn(),
  removeFromWaitlistAction: vi.fn(),
}));
vi.mock("../business/diary-actions", () => ({}));
vi.mock("../business/diary-appointment-actions", () => ({
  addAppointmentAction: vi.fn(),
  cancelAppointmentAction: vi.fn(),
  freeTimesAction: vi.fn(),
  giftPressAction: vi.fn(),
  moveAppointmentAction: vi.fn(),
  noShowAction: vi.fn(),
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
}));

const CUT = "11111111-1111-4111-8111-111111111111";
const NOA = "44444444-4444-4444-8444-444444444444";
const STAFF = [
  {
    id: NOA,
    name: "נועה",
    is_active: true,
    employee_id: null,
    service_ids: [CUT],
    hours: [],
    upcoming_appointments: 0,
  },
] as StaffView[];
const row = (name: string, over: Partial<WaitlistRow> = {}): WaitlistRow => ({
  id: name,
  customer_name: name,
  phone: "+972525550118",
  service_id: CUT,
  staff_id: null,
  any_time: true,
  first_day: "2027-01-06",
  last_day: "2027-02-05",
  from_time: null,
  until_time: null,
  weekdays: null,
  called_at: null,
  called: [],
  created_at: "2027-01-05T08:00:00Z",
  appointment: null,
  fit: null,
  ...over,
});
const FIT = {
  staff_id: NOA,
  starts_at: "2027-01-07T15:00:00Z",
  ends_at: "2027-01-07T15:30:00Z",
};
const THERE = {
  id: "a1",
  staff_id: NOA,
  service_id: CUT,
  starts_at: "2027-01-08T10:00:00Z",
  ends_at: "2027-01-08T10:30:00Z",
} as WaitlistRow["appointment"];

describe.each(["he", "en"] as const)("the waiting list in %s", (locale) => {
  const m = catalogues[locale].Diary.waitlist;
  const draw = (rows: WaitlistRow[], desk = true) =>
    html(
      locale,
      <WaitlistScreen
        businessId={ID}
        timeZone="Asia/Jerusalem"
        today="2027-01-06"
        desk={desk}
        list={{ on: true, rows }}
        staff={STAFF}
        services={[{ id: CUT, name: "תספורת", duration: 30 }]}
      />,
    ).replace(/<dialog\b.*?<\/dialog>/gs, "");
  const part = (out: string, name: "fits" | "waiting") =>
    new RegExp(`data-part="${name}".*?</section>`, "s").exec(out)?.[0] ?? "";
  const has = (out: string, label: string) => out.includes(`>${esc(label)}</button>`);

  it("shows who fits with the time and its person, and who still waits with no booking", () => {
    const out = draw([row("דנה <b>", { fit: FIT }), row("אסף")]);
    const fits = part(out, "fits");
    expect(fits).toContain("<bdi>דנה &lt;b&gt;</bdi>");
    expect(/data-fit.*?<\/p>/s.exec(fits)![0]).toMatch(/17:00.*נועה/s);
    expect([has(fits, m.book), has(fits, m.move), has(fits, m.called)]).toEqual([
      true,
      false,
      true,
    ]);
    const waiting = part(out, "waiting");
    expect(waiting).toContain(esc(m.waitingTitle.replace("{count}", "1")));
    expect([has(waiting, m.book), has(waiting, m.called)]).toEqual([false, false]);
    for (const one of [fits, waiting]) expect(one).toContain('href="tel:+972525550118"');
  });

  it("offers a move to who has an appointment, says when it is, and keeps a new one second", () => {
    const fits = part(draw([row("טל", { fit: FIT, appointment: THERE })]), "fits");
    expect([has(fits, m.move), has(fits, m.another), has(fits, m.book)]).toEqual([
      true,
      true,
      false,
    ]);
    expect(fits).toMatch(/8\.1|1\/8/);
    expect(fits).toContain("12:00");
  });

  it("says what was phoned about, with its undo, also when nothing else fits", () => {
    const called = [{ starts_at: FIT.starts_at, ends_at: "2027-01-07T16:00:00Z" }];
    const out = draw([row("טל", { called, called_at: "2027-01-06T08:20:00Z" })]);
    expect(out).toContain(esc(m.fitsNone));
    const waiting = part(out, "waiting");
    expect(waiting).toContain(esc(m.calledToday.replace("{time}", "10:20")));
    expect(waiting).toContain("17:00");
    expect(waiting).toContain("18:00");
    expect(has(waiting, m.undoCall)).toBe(true);
  });

  it("names the customer on every button of her row", () => {
    const called = [{ starts_at: "2027-01-09T15:00:00Z", ends_at: "2027-01-09T16:00:00Z" }];
    const out = part(draw([row("טל", { fit: FIT, appointment: THERE, called })]), "fits");
    const buttons = [...out.matchAll(/<(?:button|a)\b[^>]*>/g)].map(([tag]) => tag);
    // Call, called, move, another, undo, and remove twice: one for each width.
    expect(buttons).toHaveLength(7);
    for (const tag of buttons) expect(tag).toMatch(/aria-label="[^"]*טל/);
  });

  it("writes weekdays with the word for a day once", () => {
    const out = draw([row("טל", { weekdays: [0, 1] }), row("דנה", { weekdays: [6] })]);
    expect(out).toContain(locale === "he" ? "רק בימים ראשון ושני" : "only on Sunday and Monday");
    expect(out).toContain(locale === "he" ? "רק ביום שבת" : "only on Saturday");
  });

  it("says that nothing will fit a treatment that is gone", () => {
    expect(draw([row("טל", { service_id: NOA })])).toContain(esc(m.noFitEver));
  });

  it("lets a viewer read and call, and nothing else", () => {
    const out = draw([row("טל", { fit: FIT, called: [FIT] })], false);
    expect(out).toContain(esc(m.readOnly));
    expect(out).not.toContain("<button");
    expect(draw([], false)).toContain(esc(m.emptyReader));
  });

  it("invites to add the first one", () => {
    const out = draw([]);
    expect(out).toContain(esc(m.emptyTitle));
    expect(out.match(new RegExp(`>${m.add}</button>`, "g"))).toHaveLength(1);
  });

  it.each([
    ["off", "/diary/settings"],
    ["paused", "/diary/switch"],
    ["google", null],
  ] as const)("says why there is no list: %s", (why, way) => {
    const none = (manage: boolean) =>
      html(locale, <NoWaitlist businessId={ID} why={why} manage={manage} />);
    expect(none(true)).toContain(esc(m.none[why]));
    expect(none(true).includes(`${ID}${way}"`)).toBe(way !== null);
    expect(none(false)).not.toContain(`${ID}${way}"`);
  });

  // ---- the two counts, which come after the page -----------------------------------------------------------------
  it("has the numbers on the button only once they are known, and not a zero", () => {
    const face = (count: { waiting: number; fits: number } | null | undefined) =>
      html(locale, <WaitlistButtonFace count={count} />);
    const plain = esc(m.button.label);
    expect([face(undefined), face(null), face({ waiting: 0, fits: 0 })]).toEqual([
      plain,
      plain,
      plain,
    ]);
    expect(face({ waiting: 5, fits: 0 }).match(/data-slot="badge"/g)).toHaveLength(1);
    expect(face({ waiting: 5, fits: 1 }).match(/data-slot="badge"/g)).toHaveLength(2);
  });

  it("says on the overview who fits with no name, and 'nothing waits' only after a count of 0", () => {
    const w = catalogues[locale].Dashboard.waiting;
    const line = (count: { waiting: number; fits: number } | null | undefined, alone: boolean) =>
      html(locale, <WaitlistLineFace count={count} alone={alone} href="/list" />);
    expect(line({ waiting: 5, fits: 2 }, true)).toMatch(/href="\/list".*2 /s);
    expect(line({ waiting: 5, fits: 0 }, true)).toContain(esc(w.none));
    expect(line({ waiting: 5, fits: 0 }, false)).toBe("");
    for (const alone of [true, false]) {
      expect(line(null, alone)).toContain(esc(w.waitlistUnknown));
      expect(line(undefined, alone)).not.toContain(esc(w.none));
    }
  });
});
