// The staff screen (T348), rendered to markup in both locales: what each role gets, the empty states, inactive people,
// a treatment with no length, the week from Sunday, everyone's time off, and the words for each answer of an action.
// Clicks, focus and the dialogs are proven in the browser (`tests/e2e/diary-staff.spec.ts`).
import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import type { StaffView, TimeOffView } from "../api/diary";
import type { DiaryState } from "../business/diary-actions";
import { DiaryStaffScreen, type Treatment } from "./diary-staff-screen";
import { DiaryStatus } from "./diary-staff-status";

vi.mock("../business/diary-actions", () => ({
  addTimeOffAction: vi.fn(),
  removeTimeOffAction: vi.fn(),
  reviewTimeOffAction: vi.fn(),
  saveStaffAction: vi.fn(),
  setStaffActiveAction: vi.fn(),
}));

const CUT = "11111111-1111-4111-8111-111111111111";
const DYE = "22222222-2222-4222-8222-222222222222";
const NOA = "44444444-4444-4444-8444-444444444444";
const MAYA = "55555555-5555-4555-8555-555555555555";
const SERVICES: Treatment[] = [
  { id: CUT, name: "תספורת", duration: 30 },
  { id: DYE, name: "צבע", duration: null },
];
const person = (over: Partial<StaffView>): StaffView => ({
  id: NOA,
  name: "נועה",
  is_active: true,
  employee_id: null,
  service_ids: [CUT, DYE],
  hours: [
    { weekday: 0, starts_at: "09:00", ends_at: "12:30" },
    { weekday: 0, starts_at: "13:00", ends_at: "16:00" },
  ],
  upcoming_appointments: 0,
  ...over,
});
const STAFF = [
  person({}),
  person({ id: MAYA, name: "מאיה", is_active: false, service_ids: [], hours: [] }),
];
const off = (over: Partial<TimeOffView>): TimeOffView => ({
  id: CUT,
  staff_id: NOA,
  starts_at: "2027-01-09T22:00:00Z",
  ends_at: "2027-01-14T22:00:00Z",
  ...over,
});

describe.each(["he", "en"] as const)("the staff screen in %s", (locale) => {
  const m = catalogues[locale].Diary;
  const draw = (over: Partial<React.ComponentProps<typeof DiaryStaffScreen>> = {}) =>
    html(
      locale,
      <DiaryStaffScreen
        businessId={ID}
        timeZone="Asia/Jerusalem"
        manage
        staff={STAFF}
        services={SERVICES}
        timeOff={[]}
        today="2027-01-01"
        {...over}
      />,
    );
  const buttons = (out: string) =>
    [...out.matchAll(/<button\b(?![^>]*aria-pressed)[^>]*>(.*?)<\/button>/gs)].map((b) =>
      b[1]!.replace(/<[^>]+>/g, ""),
    );
  // Not the dialogs: they are in the page, closed.
  const page = (out: string) => out.replace(/<dialog\b.*?<\/dialog>/gs, "");

  it("shows the people, the inactive one marked, and the chosen one's week from Sunday with its break", () => {
    const out = draw();
    expect(out).toMatch(/aria-pressed="true"[^>]*>.*?נועה.*?aria-pressed="false"[^>]*>.*?מאיה/s);
    expect(out).toContain(esc(m.inactive));
    const rows = [...out.matchAll(/<tr [^>]*data-weekday="(\d)"[^>]*>(.*?)<\/tr>/gs)];
    expect(rows.map((row) => row[1])).toEqual(["0", "1", "2", "3", "4", "5", "6"]);
    expect(rows[0]![2]).toContain("09:00–16:00");
    expect(rows[0]![2]).toContain("12:30–13:00");
    expect(rows[1]![2]).toContain(esc(m.hours.off));
  });

  it("marks a treatment with no length and links to the services", () => {
    const out = draw();
    expect(out).toContain(esc(m.treatments.noLength));
    expect(out).toContain(esc(m.treatments.fix));
    expect(out).toContain(`/businesses/${ID}/details/services"`);
    expect(draw({ services: [SERVICES[0]!] })).not.toContain(esc(m.treatments.fix));
  });

  it("says that there are no treatments in the Brain, and links there", () => {
    const out = draw({ services: [] });
    expect(out).toContain(esc(m.noServices));
    expect(out).toContain(`/businesses/${ID}/details/services"`);
  });

  it("lists the person's time off and everyone's, the latter marked, in whole days", () => {
    const out = page(
      draw({
        timeOff: [
          off({}),
          off({ id: DYE, staff_id: null, ends_at: "2027-01-10T22:00:00Z" }),
          off({ id: NOA, staff_id: MAYA }),
        ],
      }),
    );
    const entries = [...out.matchAll(/<li [^>]*data-entry[^>]*>(.*?)<\/li>/gs)].map((e) => e[1]!);
    expect(entries).toHaveLength(2);
    expect(entries[0]).toContain("14");
    expect(entries[0]).not.toContain("15");
    expect(entries[0]).not.toContain(esc(m.timeOff.everyone));
    expect(entries[1]).toContain(esc(m.timeOff.everyone));
  });

  it("removes days off and a block of part of a day each in its own words", () => {
    const block = {
      starts_at: "2027-01-12T15:00:00Z",
      ends_at: "2027-01-12T16:30:00Z",
    };
    const out = page(draw({ timeOff: [off({}), off({ id: DYE, ...block })] }));
    const labels = [...out.matchAll(/<button\b[^>]*aria-label="([^"]*)"/g)].map((b) => b[1]!);
    expect(labels).toHaveLength(2);
    expect(labels[0]).toContain(esc(m.timeOff.removeLabel.split("{")[0]!));
    expect(labels[1]).toContain(esc(m.block.removeLabel.split("{")[0]!));
  });

  it("gives the owner the controls", () => {
    expect(buttons(page(draw({ timeOff: [off({})] })))).toEqual([
      m.add,
      m.person.edit,
      m.person.deactivate,
      m.timeOff.remove,
      m.timeOff.add,
    ]);
  });

  it("gives an operator or a viewer no control that changes anything", () => {
    const out = draw({ manage: false, timeOff: [off({})] });
    expect(buttons(out)).toEqual([]);
    expect(out).not.toMatch(/<(form|input|dialog)\b/);
    expect(out).toContain(esc(m.readOnly));
    expect(out).toContain("09:00–16:00");
    expect(buttons(draw({ manage: false, staff: [] }))).toEqual([]);
  });

  it("with nobody yet says what to do, with the one button for it", () => {
    const out = draw({ staff: [] });
    expect(out).toContain(esc(m.emptyTitle));
    expect(out).toContain(esc(m.emptyText));
    expect(buttons(out)).toEqual([m.add]);
  });

  it.each([[STAFF], [[]]])("links to the draft that fills it in, for who manages", (staff) => {
    const link = (over: Partial<React.ComponentProps<typeof DiaryStaffScreen>>) =>
      /<a [^>]*data-fill[^>]*>.*?<\/a>/s.exec(draw({ staff, ...over }))?.[0];
    expect(link({ fill: "start" })).toContain(esc(m.fill));
    expect(link({ fill: "start" })).toContain(`/businesses/${ID}/diary/draft"`);
    expect(link({ fill: "open" })).toContain(esc(m.mode.toDraft));
    expect(link({})).toBeUndefined();
    expect(link({ fill: "start", manage: false })).toBeUndefined();
  });

  it.each([
    ["saved", "status"],
    ["removed", "status"],
    ["limit", "alert"],
    ["too_many", "alert"],
    ["forbidden", "alert"],
    ["gone", "alert"],
    ["unavailable", "alert"],
    ["mode_refused", "alert"],
    ["error", "alert"],
  ] as const)("says %s in its own words, as a %s", (status, role) => {
    const out = html(locale, <DiaryStatus state={{ status } as DiaryState} />);
    expect(out).toMatch(
      new RegExp(`<p role="${role}"[^>]*data-result="${status}">${esc(m.results[status])}</p>`),
    );
  });
});
