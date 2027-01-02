// The diary's screen (T349), rendered to markup in both locales: what each role gets, the day's words for a screen
// reader, cancelled and no-show, one appointment's controls, a treatment with no length, and the words for each
// refusal. Clicks, focus and the dialogs' steps are proven in the browser (`tests/e2e/diary.spec.ts`).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AppointmentView, GiftDay, GiftMarkView, StaffView } from "../api/diary";
import type { AppointmentProblem } from "../business/diary-appointment-actions";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import { AppointmentDialog } from "./diary-appointment";
import { DiaryGoogle } from "./diary-google";
import { useProblemText } from "./diary-problem";
import { DiaryScreen } from "./diary-screen";

vi.mock("../business/diary-actions", () => ({
  addTimeOffAction: vi.fn(),
  removeTimeOffAction: vi.fn(),
  reviewTimeOffAction: vi.fn(),
  saveStaffAction: vi.fn(),
  setStaffActiveAction: vi.fn(),
}));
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
const DYE = "22222222-2222-4222-8222-222222222222";
const NOA = "44444444-4444-4444-8444-444444444444";
const SERVICES = [
  { id: CUT, name: "תספורת", duration: 30 },
  { id: DYE, name: "צבע", duration: null },
];
const STAFF: StaffView[] = [
  {
    id: NOA,
    name: "נועה",
    is_active: true,
    employee_id: null,
    service_ids: [CUT, DYE],
    hours: [{ weekday: 2, starts_at: "09:00", ends_at: "17:00" }],
    upcoming_appointments: 0,
  },
];
const appointment = (over: Partial<AppointmentView> = {}): AppointmentView => ({
  id: "a1",
  staff_id: NOA,
  service_id: CUT,
  service_name: "תספורת",
  starts_at: "2027-01-05T08:00:00Z",
  ends_at: "2027-01-05T08:30:00Z",
  customer_name: "דנה לוי",
  phone: "+972501234567",
  status: "booked",
  answers: [],
  customer_change: null,
  ...over,
});
// The gift beside the one appointment (T373).
const giftDay = (over: Partial<GiftMarkView> = {}): GiftDay => ({
  visits: 5,
  gift: "חפיפה <קטנה>",
  marks: { a1: { visit: 5, due: true, given: false, refusal: null, ...over } },
  due_today: 1,
});
const OFF = {
  id: "off",
  staff_id: null,
  starts_at: "2027-01-05T11:00:00Z",
  ends_at: "2027-01-05T12:00:00Z",
};

beforeEach(() => vi.useFakeTimers({ now: new Date("2027-01-05T08:10:00Z"), toFake: ["Date"] }));
afterEach(() => vi.useRealTimers());

describe.each(["he", "en"] as const)("the diary in %s", (locale) => {
  const m = catalogues[locale].Diary;
  const draw = (over: Partial<React.ComponentProps<typeof DiaryScreen>> = {}) =>
    html(
      locale,
      <DiaryScreen
        businessId={ID}
        timeZone="Asia/Jerusalem"
        day="2027-01-05"
        today="2027-01-05"
        desk
        manage
        staff={STAFF}
        services={SERVICES}
        appointments={[appointment()]}
        timeOff={[OFF]}
        dated={[]}
        {...over}
      />,
    );
  // Not the dialogs: they are in the page, closed.
  const page = (out: string) => out.replace(/<dialog\b.*?<\/dialog>/gs, "");
  const has = (out: string, label: string) => page(out).includes(`>${esc(label)}</button>`);

  it("gives the owner both controls, the operator no block and the viewer none", () => {
    const owner = draw();
    expect([has(owner, m.day.add), has(owner, m.day.block)]).toEqual([true, true]);
    expect(has(owner, m.timeOff.remove)).toBe(true);
    const operator = draw({ manage: false });
    expect([has(operator, m.day.add), has(operator, m.day.block)]).toEqual([true, false]);
    expect(has(operator, m.timeOff.remove)).toBe(false);
    const viewer = draw({ manage: false, desk: false });
    expect([has(viewer, m.day.add), has(viewer, m.day.block)]).toEqual([false, false]);
    expect(viewer).toContain(esc(m.day.readOnly));
    expect(viewer).not.toContain("data-add");
  });

  // T354: while the appointments are copied back to Google, and after the move.
  it.each(["paused", "before"] as const)(
    "offers the owner no change while %s, and says why",
    (locked) => {
      const out = draw({ locked });
      expect([has(out, m.day.add), has(out, m.day.block)]).toEqual([false, false]);
      expect(has(out, m.timeOff.remove)).toBe(false);
      expect(out).toContain(esc(m.day[locked]));
      expect(out).not.toContain(esc(m.day.readOnly));
      // The way on is for who may take it.
      const way = `/businesses/${ID}/diary/switch"`;
      expect(out.includes(way)).toBe(locked === "paused");
      const operator = draw({ locked, manage: false });
      expect(operator).not.toContain(way);
      expect(operator).toContain(esc(locked === "paused" ? m.day.pausedOthers : m.day.before));
    },
  );

  // T394: it is drawn before anything of the list was asked, also for who only reads; off, it is not there.
  it("leads to the waiting list only while there is one", () => {
    const way = `/businesses/${ID}/diary/waitlist"`;
    expect(draw()).not.toContain(way);
    const viewer = draw({ waitlist: true, manage: false, desk: false });
    expect(viewer).toContain(way);
    expect(viewer).toContain('data-waitlist="asking"');
    expect(page(viewer)).not.toContain(`>${esc(m.day.add)}</button>`);
  });

  it("lets the server decide which day today is, on a diary left open overnight", () => {
    const link = new RegExp(`<a href="([^"]*)"[^>]*>${esc(m.day.today)}</a>`).exec(draw())!;
    expect(link[1]).toMatch(new RegExp(`/businesses/${ID}/diary$`));
  });

  it("removes a block of part of a day in a block's words", () => {
    expect(draw()).toContain(`aria-label="${esc(m.block.removeLabel.split("{")[0]!)}`);
  });

  it("says each entry of the grid with its times in words, in the business's zone", () => {
    const out = draw();
    expect(out).toContain(
      `aria-label="${esc(
        m.day.appointmentText
          .replace("{customer}", "דנה לוי")
          .replace("{from}", "10:00")
          .replace("{to}", "10:30")
          .replace("{service}", "תספורת"),
      )}"`,
    );
    expect(out).toContain(
      esc(
        m.day.blockText
          .replace("{label}", m.day.blocked)
          .replace("{from}", "13:00")
          .replace("{to}", "14:00"),
      ),
    );
  });

  it("keeps a cancelled one out of the grid, under a closed list, and marks a no-show", () => {
    const out = draw({
      appointments: [
        appointment({ status: "cancelled", customer_name: "בוטלה" }),
        appointment({ id: "a2", status: "no_show", customer_name: "חסרה" }),
      ],
    });
    const grid = /data-grid.*data-phone/s.exec(out)![0];
    expect(grid).not.toContain("בוטלה");
    expect(grid).toContain('data-appointment="no_show"');
    expect(grid).toContain(esc(m.day.noShow));
    expect(out).toMatch(/<details(?![^>]*\sopen)[^>]*data-cancelled.*בוטלה/s);
  });

  it("says a date the Brain marks closed, an empty day, and nobody on the team", () => {
    const closed = draw({
      appointments: [],
      dated: [{ on_date: "2027-01-05", is_closed: true }],
    });
    expect(closed).toContain(esc(m.day.closed));
    expect(closed).toContain(esc(m.day.empty));
    expect(draw()).not.toContain(esc(m.day.closed));
    const nobody = draw({ staff: [], appointments: [] });
    expect(nobody).toContain(esc(m.day.noStaffTitle));
    expect(nobody).toContain(`/businesses/${ID}/diary/staff`);
    expect(has(nobody, m.day.add)).toBe(false);
  });

  it("cannot choose a treatment with no length, and says why", () => {
    const out = draw();
    expect(out).toContain(
      `<option value="${DYE}" disabled="">${esc(m.new.noLength.replace("{name}", "צבע"))}`,
    );
    expect(out).toContain(esc(m.new.noLengthHint));
  });

  const dialog = (over: Partial<AppointmentView> = {}, desk = true, gift?: GiftDay | null) =>
    html(
      locale,
      <AppointmentDialog
        open
        appointment={appointment(over)}
        businessId={ID}
        timeZone="Asia/Jerusalem"
        today="2027-01-05"
        staff={STAFF}
        services={SERVICES}
        desk={desk}
        gift={gift}
        onClose={vi.fn()}
        onDone={vi.fn()}
      />,
    );
  const controls = (out: string) =>
    [m.appointment.move, m.appointment.cancel, m.appointment.noShow, m.appointment.undoNoShow]
      .map((label) => out.includes(`>${esc(label)}</button>`))
      .map(Number);

  it("offers move, cancel and, once the time started, no-show; the mark can be taken back", () => {
    expect(controls(dialog())).toEqual([1, 1, 1, 0]);
    const later = { starts_at: "2027-01-05T09:00:00Z", ends_at: "2027-01-05T09:30:00Z" };
    expect(controls(dialog(later))).toEqual([1, 1, 0, 0]);
    expect(controls(dialog({ status: "no_show" }))).toEqual([0, 0, 0, 1]);
    expect(controls(dialog({ status: "cancelled" }))).toEqual([0, 0, 0, 0]);
    expect(controls(dialog({}, false))).toEqual([0, 0, 0, 0]);
  });

  it("says that the customer moved or cancelled: on the day, its list and the window", () => {
    const out = draw({
      appointments: [
        appointment({ customer_change: "moved" }),
        appointment({ id: "a2", status: "cancelled", customer_change: "cancelled" }),
      ],
    });
    const grid = /data-grid.*data-phone/s.exec(out)![0];
    expect(grid).toMatch(new RegExp(`aria-label="[^"]*${esc(m.day.movedByCustomer)}"`));
    const list = /data-list.*?<\/section>/s.exec(out)![0];
    expect(list).toContain(esc(m.day.movedByCustomer));
    const cancelled = /<details[^>]*data-cancelled.*?<\/details>/s.exec(out)![0];
    expect(cancelled).toContain(esc(m.day.cancelledByCustomer));

    expect(dialog({ customer_change: "moved" })).toContain(esc(m.appointment.customerMoved));
    const gone = dialog({ status: "cancelled", customer_change: "cancelled" });
    expect(gone).toContain(esc(m.appointment.customerCancelled));
    expect(gone).not.toContain(esc(m.appointment.wasCancelled));
  });

  // One appointment's button in the grid, as drawn: its name for a screen reader and what is inside it.
  const entry = (out: string) =>
    /<button[^>]*aria-label="([^"]*)"[^>]*data-appointment="[^"]*"[^>]*>(.*?)<\/button>/s.exec(
      /data-grid.*data-phone/s.exec(out)![0],
    )!;
  const seen = (markup: string) => markup.replace(/<[^>]*>/g, "");

  it("keeps the name first, and the mark on a line of its own where an hour leaves room", () => {
    const [, said, inside] = entry(
      draw({
        appointments: [appointment({ customer_change: "moved", ends_at: "2027-01-05T09:00:00Z" })],
      }),
    );
    expect(said).toContain(esc(m.day.movedByCustomer));
    expect(seen(inside!).startsWith("דנה לוי")).toBe(true);
    expect(inside).toMatch(new RegExp(`data-mark="line"[^>]*>${esc(m.day.movedByCustomer)}<`));
  });

  it.each([
    ["15 minutes", "2027-01-05T08:15:00Z"],
    ["30 minutes", "2027-01-05T08:30:00Z"],
  ])("never lets the mark or a no-show push the name out of %s", (_, ends) => {
    const [, said, inside] = entry(
      draw({
        appointments: [appointment({ customer_change: "moved", status: "no_show", ends_at: ends })],
      }),
    );
    // All of it for a screen reader, the short word for the eye, after the name.
    expect(said).toContain(esc(m.day.movedByCustomer));
    expect(seen(inside!).startsWith("דנה לוי")).toBe(true);
    expect(inside).toMatch(/<span class="[^"]*shrink-0[^"]*"><bdi>דנה לוי<\/bdi><\/span>/);
    expect(inside).toMatch(new RegExp(`data-mark="short"[^>]*>[^<]*${esc(m.day.movedShort)}<`));
    expect(seen(inside!)).toContain(esc(m.day.noShow));
    expect(inside).not.toContain(esc(m.day.movedByCustomer));
  });

  it("says on the closed list that a customer cancelled, and only then", () => {
    const summary = (over: Partial<AppointmentView>[]) =>
      /<details[^>]*data-cancelled[^>]*>\s*<summary[^>]*>(.*?)<\/summary>/s.exec(
        draw({
          appointments: over.map((one, i) =>
            appointment({ id: `c${i}`, status: "cancelled", ...one }),
          ),
        }),
      )![1]!;
    const told = summary([{ customer_change: "cancelled" }, {}]);
    expect(told).toContain(esc(m.day.cancelled.replace("{count}", "2")));
    expect(told).toContain("data-by-customer");
    expect(seen(told)).toContain(locale === "he" ? "מצד הלקוח" : "by the customer");
    // Moved by the customer and cancelled by the desk since is not theirs.
    expect(summary([{}])).not.toContain("data-by-customer");
  });

  it("says nothing of the customer where the desk was the last to change it", () => {
    const out = draw({
      appointments: [appointment(), appointment({ id: "a2", status: "cancelled" })],
    });
    for (const words of [m.day.movedByCustomer, m.day.cancelledByCustomer]) {
      expect(out).not.toContain(esc(words));
    }
    expect(dialog()).not.toContain(esc(m.appointment.customerMoved));
    expect(dialog({ status: "cancelled" })).toContain(esc(m.appointment.wasCancelled));
  });

  it("shows each salon question with the customer's words as text, or that it was not answered", () => {
    const asked = ["צבעתם בחצי השנה האחרונה?", "יש העדפה לאורך?"];
    const out = dialog({
      answers: [
        { question: asked[0]!, answer: '<img src=x onerror="alert(1)">' },
        { question: asked[1]!, answer: null },
      ],
    });
    const rows = [
      ...out.matchAll(/<div data-question[^>]*><dt[^>]*>(.*?)<\/dt><dd[^>]*>(.*?)<\/dd>/g),
    ];
    expect(
      rows.map(([, question, answer]) => [question, answer!.replace(/<\/?(bdi|span)[^>]*>/g, "")]),
    ).toEqual([
      [`<bdi>${esc(asked[0]!)}</bdi>`, esc('<img src=x onerror="alert(1)">')],
      [`<bdi>${esc(asked[1]!)}</bdi>`, esc(m.appointment.notAnswered)],
    ]);
    expect(out).not.toContain("<img");
    expect(dialog()).not.toContain("data-question");
  });

  it("shows the phone as a link to call", () => {
    expect(dialog()).toMatch(/<a href="tel:\+972501234567"[^>]*>.*?\+972 50-123-4567/s);
  });

  it("offers nothing on a business that books through Google", () => {
    const out = html(locale, <DiaryGoogle />);
    expect(out).toContain(esc(m.day.google));
    expect(out).not.toMatch(/<button|<input|<a /);
  });

  it("has words for every refusal", () => {
    const all: Record<AppointmentProblem, string> = {
      too_many: m.results.too_many,
      forbidden: m.results.forbidden,
      gone: m.results.gone,
      unavailable: m.results.unavailable,
      error: m.results.error,
      paused: m.results.paused,
      diary_off: m.problems.diary_off,
      time_taken: m.problems.time_taken,
      time_not_free: m.problems.time_not_free,
      was_cancelled: m.problems.was_cancelled,
      was_no_show: m.problems.was_no_show,
      mark_kept: m.problems.mark_kept,
      maybe_saved: m.problems.maybe_saved,
      not_started: m.problems.not_started,
      key_used: m.problems.key_used,
      gift_off: m.problems.gift_off,
      gift_not_due: m.problems.gift_not_due,
      gift_not_started: m.problems.gift_not_started,
      waitlist_gone: m.problems.waitlist_gone,
    };
    const statuses = Object.keys(all) as AppointmentProblem[];
    function Said() {
      const text = useProblemText();
      return statuses.map((status) => <p key={status}>{text({ status })}</p>);
    }
    expect(html(locale, <Said />)).toBe(
      statuses.map((status) => `<p>${esc(all[status])}</p>`).join(""),
    );
  });

  // ---- the gift of a regular customer (T373) --------------------------------------------------------------------
  const g = () => catalogues[locale].Diary.gift.window;
  const filled = (words: string, visit: number) =>
    words.replace("{visit}", String(visit)).replace("{visits}", "5");
  const listOf = (out: string) => /data-list.*?<\/section>/s.exec(out)![0];

  it("marks a due appointment in the grid, to a screen reader too, and in the phone's list", () => {
    const out = draw({ gift: giftDay() });
    const [, said, inside] = entry(out);
    expect(said).toContain(esc(m.day.gift));
    expect(inside).toMatch(new RegExp(`data-mark="gift"[^>]*>[^<]*${esc(m.day.gift)}`));
    expect(seen(inside!).startsWith("דנה לוי")).toBe(true);
    expect(listOf(out)).toMatch(new RegExp(`data-mark="gift"[^>]*>${esc(m.day.gift)}<`));
  });

  it("keeps the mark in sight on a 15-minute appointment, whatever the name's length", () => {
    const short = appointment({ ends_at: "2027-01-05T08:15:00Z" });
    const [, , inside] = entry(draw({ gift: giftDay(), appointments: [short] }));
    expect(inside).toMatch(/<span class="[^"]*min-w-0[^"]*"><bdi>דנה לוי<\/bdi><\/span>/);
    expect(inside).toMatch(/<span class="[^"]*shrink-0[^"]*" data-mark="gift">/);
  });

  it.each([
    ["off or on Google", null],
    ["not due", giftDay({ due: false, visit: 3, refusal: "gift_not_due" })],
    ["given", giftDay({ due: false, given: true })],
  ])("has no mark on the day when the gift is %s", (_name, gift) => {
    expect(draw({ gift })).not.toContain('data-mark="gift"');
  });

  it("shows the visit in the window, and the gift with its button when it is due", () => {
    const due = dialog({}, true, giftDay());
    expect(due).toContain(esc(filled(g().due, 5)));
    expect(due).toContain(`<bdi>${esc("חפיפה <קטנה>")}</bdi>`);
    expect(due).toContain(`>${esc(g().give)}</button>`);
    expect(due).toContain(esc(g().waits));
    expect(due).not.toContain(esc(g().later));

    const counted = dialog({}, true, giftDay({ due: false, visit: 3, refusal: "gift_not_due" }));
    expect(counted).toContain(esc(filled(g().count, 3)));
    expect(counted).not.toContain(esc(g().give));
    expect(counted).not.toContain("<bdi>חפיפה");
  });

  it("offers no button to a viewer, nor before the appointment's day, and says from when", () => {
    const viewer = dialog({}, false, giftDay());
    expect(viewer).toContain(esc(filled(g().due, 5)));
    expect(viewer).not.toContain(`>${esc(g().give)}</button>`);
    const early = dialog({}, true, giftDay({ refusal: "not_started" }));
    expect(early).toContain(esc(g().later));
    expect(early).not.toContain(`>${esc(g().give)}</button>`);
  });

  it("says that it was given, with undo at the desk only", () => {
    const given = giftDay({ due: false, given: true });
    const desk = dialog({}, true, given);
    expect(desk).toContain(esc(g().given));
    expect(desk).toContain(esc(g().restart));
    expect(desk).toContain(`>${esc(g().undo)}</button>`);
    expect(dialog({}, false, given)).not.toContain(`>${esc(g().undo)}</button>`);
  });

  it("says nothing of a gift in the window when there is none", () => {
    expect(dialog()).not.toContain("data-gift");
    expect(dialog({ status: "cancelled" }, true, { ...giftDay(), marks: {} })).not.toContain(
      "data-gift",
    );
  });
});
