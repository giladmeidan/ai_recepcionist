// The page that switches diaries (T354), drawn for each thing it can know: loading, what is ahead in Google, a changed
// list, a refusal beside what it is about, the way back, its copy, where it stopped, without Google, and each end. What
// the presses do is in `business/diary-switch.test.ts` and, in a browser, in `diary-switch.spec.ts`.
import { describe, expect, it, vi } from "vitest";
import type { BackAppointment, BackView, SwitchReason } from "../api/diary-switch";
import { choicesFor, type Seen, type SwitchRow } from "../business/diary-switch";
import { catalogues, esc, html, ID } from "../test-support/businesses";

vi.mock("../business/diary-switch-actions", () => ({}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ replace: vi.fn() }),
}));
const dialog = vi.hoisted(() => ({ props: null as null | Record<string, unknown> }));
vi.mock("@aibos/ui", async (original) => ({
  ...(await original<typeof import("@aibos/ui")>()),
  ConfirmDialog: (props: Record<string, unknown>) => {
    dialog.props = props;
    return null;
  },
}));

import { focusSaid, mustSee, SwitchView, type View } from "./diary-switch-screen";

const ZONE = "Asia/Jerusalem";
const row = (id: string, customer_name: string, over: Partial<SwitchRow> = {}): SwitchRow => ({
  id,
  service_name: "פן",
  customer_name,
  // Sunday 10 January 2027, 10:00 to 10:45 in Israel.
  starts_at: "2027-01-10T08:00:00Z",
  ends_at: "2027-01-10T08:45:00Z",
  staff_id: null,
  too_long: false,
  ...over,
});
const seenWith = (over: Partial<Seen> = {}): Seen => ({
  seen_at: "2027-01-05T08:00:00Z",
  until: "2027-07-04T08:00:00Z",
  fingerprint: "f",
  google_read: true,
  appointments: [],
  events: [],
  removed: [],
  cancelled_here: [],
  already_here: 0,
  gone: [],
  not_read: [],
  blocks_kept: 0,
  ...over,
});
const TWO = [
  { id: "dana", name: "דנה" },
  { id: "noa", name: "נועה" },
];
type Own = Extract<View, { at: "own" }>;
const own = (seen: Seen, over: Partial<Own> = {}, people = TWO): Own => ({
  at: "own",
  seen,
  people,
  choices: choicesFor(seen, people),
  difference: null,
  changed: false,
  notice: null,
  ...over,
});
const refused = (reason: SwitchReason, ids: string[] = []) =>
  ({ kind: "problem", problem: { status: "refused", reason, ids } }) as const;

const copied = (id: string, over: Partial<BackAppointment> = {}): BackAppointment => ({
  appointment_id: id,
  service_name: "פן",
  customer_name: "מיכל ברק",
  person: "נועה",
  starts_at: "2027-01-10T08:00:00Z",
  ends_at: "2027-01-10T08:45:00Z",
  booked: true,
  event_id: `event-${id}`,
  version: "1",
  google_starts_at: "2027-01-10T09:00:00Z",
  google_ends_at: "2027-01-10T09:45:00Z",
  google_all_day: false,
  google_series: false,
  ...over,
});
type Back = Extract<View, { at: "back" }>;
const back = (view: Partial<BackView> = {}, over: Partial<Back> = {}): Back => ({
  at: "back",
  view: {
    paused_at: null,
    google: "read",
    total: 12,
    copied: 0,
    to_add: 12,
    to_move: 0,
    removals: [],
    conflicts: [],
    time_off: 0,
    can_leave: false,
    ...view,
  },
  keeps: {},
  failed: [],
  fresh: [],
  notice: null,
  ...over,
});
const PAUSED = "2027-01-05T08:00:00Z";

describe.each(["he", "en"] as const)("the switch of diaries in %s", (locale) => {
  const m = catalogues[locale].Diary.switch;
  const prefix = locale === "he" ? "" : "/en";
  const nothing = () => {};
  const draw = (view: View, { busy = null as null | "press", local = true } = {}) =>
    html(
      locale,
      <SwitchView
        businessId={ID}
        timeZone={ZONE}
        mode="google"
        local={local}
        view={view}
        busy={busy}
        onChoose={nothing}
        onKeep={nothing}
        onPress={nothing}
        onCopy={nothing}
        onStay={nothing}
        onLeave={nothing}
        onAgain={nothing}
      />,
    );
  const button = (out: string, text: string) =>
    [...out.matchAll(/<button\b[^>]*>.*?<\/button>/gs)]
      .map(([one]) => one)
      .find((one) => one.includes(esc(text)));
  const off = (out: string, text: string) => / disabled=""/.test(button(out, text) ?? "missing");
  const href = (path: string) => `href="${prefix}/businesses/${ID}/${path}"`;
  const rows = (out: string, group: string) => out.split(`data-row="${group}"`).slice(1);

  it("says what it is doing while Google is read", () => {
    const out = draw({ at: "loading" });
    expect(out).toContain(`role="status"`);
    expect(out).toContain(esc(m.loading.own));
  });

  it("says politely that the wait is over, in a region that was in the page before", () => {
    const said = (view: View) =>
      /<p role="status"[^>]*data-ready[^>]*>([^<]*)</.exec(draw(view))![1];
    expect(said({ at: "loading" })).toBe("");
    expect(said(own(seenWith()))).toBe(esc(m.listReady));
    expect(said(back())).toBe(esc(m.checked));
    // These are said by the heading that takes the focus.
    expect(said(own(seenWith(), { changed: true }))).toBe("");
    expect(said(back({ paused_at: PAUSED }))).toBe("");
  });

  it("what is different afterwards stands before the press, and after what there is to read, both ways", () => {
    const seen = seenWith({ gone: [row("g", "גילה")] });
    const removals = [copied("r")];
    for (const [out, list, press] of [
      [draw(own(seen)), 'data-group="gone"', m.own.press],
      [draw(back({ removals })), 'data-group="removals"', m.back.press],
      [draw(back({ removals, paused_at: PAUSED })), 'data-group="removals"', m.back.stopped.goOn],
    ] as const) {
      const order = [list, "data-after", button(out, press)!].map((one) => out.indexOf(one));
      expect(order).toEqual([...order].sort((a, b) => a - b));
      expect(order).not.toContain(-1);
    }
    const none = draw(back({ google: "none", can_leave: true }));
    expect(none.indexOf("data-after")).toBeLessThan(none.indexOf(button(none, m.back.leave)!));
  });

  it("says that it could not check, and offers to check again", () => {
    const out = draw({ at: "unknown", notice: { kind: "problem", problem: { status: "error" } } });
    expect(out).toContain(esc(m.problems.load));
    expect(button(out, m.again)).toBeDefined();
    const lost = draw({
      at: "unknown",
      notice: { kind: "problem", problem: { status: "unavailable" } },
    });
    expect(lost).toContain(esc(m.problems.lostUnknown));
    expect(lost).not.toContain(esc(m.problems.load));
  });

  describe("to our diary", () => {
    it("is off until every appointment has a person, and marks the one that has none", () => {
      const seen = seenWith({
        appointments: [row("a", "רותם לוי", { staff_id: "dana" }), row("b", "מיכל ברק")],
      });
      const out = draw(own(seen));
      expect(off(out, m.own.press)).toBe(true);
      const [first, second] = rows(out, "appointments");
      expect(first).toContain("10:00");
      expect(first).not.toContain('aria-invalid="true"');
      expect(second).toContain('aria-invalid="true"');
      expect(out).toContain('data-left="some"');

      const choices = { ...choicesFor(seen, TWO), people: { a: "dana", b: "noa" } };
      const ready = draw(own(seen, { choices }));
      expect(off(ready, m.own.press)).toBe(false);
      expect(ready).toContain(esc(m.own.ready));
    });

    it("says, before the press, that Google and our diary will not know of each other", () => {
      const out = draw(own(seenWith()));
      for (const text of Object.values(m.own.after)) expect(out).toContain(esc(text));
      expect(out).toContain(esc(m.own.empty));
      expect(out).toContain(locale === "he" ? "4 ביולי 2027" : "July 4, 2027");
      expect(off(out, m.own.press)).toBe(false);
    });

    it("shows an event of the owner, and a whole series as one line", () => {
      const event = {
        key: "e",
        title: "ספק <b>",
        starts_at: "2027-01-11T07:00:00Z",
        ends_at: "2027-01-11T08:00:00Z",
        all_day: false,
        times: 1,
      };
      const out = draw(
        own(seenWith({ events: [event, { ...event, key: "s", title: "", times: 25 }] })),
      );
      const [one, series] = rows(out, "events");
      expect(one).toContain(esc("ספק <b>"));
      expect(one).toContain(`selected="">${esc(m.own.events.everyone)}`);
      expect(one).toContain(esc(m.own.events.nobody));
      expect(series).toContain(esc(m.own.events.untitled));
      expect(series).toContain("25");
      // One active person: everyone is that person.
      const alone = draw(own(seenWith({ events: [event] }), {}, [TWO[0]!]));
      expect(rows(alone, "events")[0]).not.toContain("דנה");
    });

    it("names what was cancelled here first, and it stays cancelled unless the owner says otherwise", () => {
      const out = draw(
        own(
          seenWith({
            cancelled_here: [row("c", "יעל כהן"), row("d", "שיר לביא", { too_long: true })],
            appointments: [row("a", "רותם לוי", { staff_id: "dana" })],
          }),
        ),
      );
      expect(out.indexOf('data-group="cancelled_here"')).toBeLessThan(
        out.indexOf('data-group="appointments"'),
      );
      const [open, long] = rows(out, "cancelled_here");
      expect(open).toContain(`selected="">${esc(m.own.cancelled.stays)}`);
      expect(long).toContain(esc(m.own.cancelled.tooLong));
      expect(off(out, m.own.press)).toBe(false);
    });

    it("names what will not move, and says what stays as it is", () => {
      const out = draw(
        own(
          seenWith({
            removed: [row("r", "רינה")],
            gone: [row("g", "גילה")],
            not_read: [row("n", "ניצה")],
            already_here: 2,
            blocks_kept: 1,
          }),
        ),
      );
      for (const [group, name, words] of [
        ["removed", "רינה", m.own.removed],
        ["gone", "גילה", m.own.gone],
        ["not_read", "ניצה", m.own.notRead],
      ] as const) {
        const card = out.split(`data-group="${group}"`)[1]!;
        expect(card.slice(0, card.indexOf("</ul>"))).toContain(name);
        expect(card).toContain(esc(words.text));
      }
      expect(out).not.toContain(esc(m.own.empty));
    });

    it("without Google: says that nothing was checked, and how to connect it", () => {
      const out = draw(own(seenWith({ google_read: false })));
      expect(out).toContain(esc(m.own.noGoogleText));
      expect(out).toContain(href("integrations"));
      expect(out).not.toContain(esc(m.own.empty));
      expect(off(out, m.own.press)).toBe(false);
    });

    it("an appointment that became a whole day stops the press, with what to do about it", () => {
      const out = draw(own(seenWith({ appointments: [row("a", "רותם", { too_long: true })] })));
      expect(off(out, m.own.press)).toBe(true);
      expect(rows(out, "appointments")[0]).toContain(esc(m.own.row.event_too_long));
      expect(button(out, m.again)).toBeDefined();
    });

    it("a list that changed: nothing was saved, and what is new or otherwise is marked", () => {
      const seen = seenWith({
        appointments: [row("a", "רותם"), row("b", "מיכל"), row("c", "יעל")],
      });
      const out = draw(
        own(seen, { changed: true, difference: { fresh: ["b"], changed: ["c"], left: 1 } }),
      );
      expect(out).toContain(esc(m.own.changedTitle));
      const [same, fresh, moved] = rows(out, "appointments");
      expect(same).not.toContain(esc(m.fresh));
      expect(fresh).toContain(esc(m.fresh));
      expect(moved!.slice(0, moved!.indexOf("<select"))).toContain(esc(m.moved));
    });

    it("marks what changed in the lists that are only read too, and counts all of it", () => {
      const seen = seenWith({
        appointments: [row("a", "רותם", { staff_id: "dana" })],
        removed: [row("r", "רינה")],
        gone: [row("g", "גילה"), row("same", "אורית")],
        not_read: [row("n", "ניצה")],
      });
      const difference = { fresh: ["n"], changed: ["r", "g"], left: 0 };
      const out = draw(own(seen, { changed: true, difference }));
      const list = (group: string) =>
        out.split(`data-group="${group}"`)[1]!.split("</ul>")[0]!.split("<li").slice(1);
      expect(list("removed")[0]).toContain(`>${esc(m.moved)}<`);
      expect(list("gone")[0]).toContain(`>${esc(m.moved)}<`);
      expect(list("gone")[1]).not.toContain(`>${esc(m.moved)}<`);
      expect(list("not_read")[0]).toContain(`>${esc(m.fresh)}<`);
      expect(out.split("data-changed")[1]!.split("</div>")[0]).toContain("3");
      // The press is on, and would accept all of this.
      expect(off(out, m.own.press)).toBe(false);
    });

    it("after a lost answer with no Google: nothing is said of booking in Google", () => {
      const notice = { kind: "lost", about: "own" } as const;
      const out = draw(own(seenWith({ google_read: false }), { notice }));
      expect(out).toContain(esc(m.problems.lost.ownNoGoogle));
      expect(out).not.toContain(esc(m.problems.lost.own));
      expect(draw(own(seenWith(), { notice }))).toContain(esc(m.problems.lost.own));
    });

    it("a refusal stands on the rows it is about", () => {
      const seen = seenWith({ appointments: [row("a", "רותם"), row("b", "מיכל")] });
      const notice = refused("same_hour", ["a", "b"]);
      const out = draw(own(seen, { notice }));
      for (const one of rows(out, "appointments")) expect(one).toContain(esc(m.own.row.same_hour));
      expect(out).toContain(esc(m.problems.reason.same_hour));
      // The other of the two is in our diary already, and not on the list.
      const here = draw(own(seen, { notice: refused("same_hour", ["a", "elsewhere"]) }));
      expect(here).toContain(esc(m.problems.reason.same_hour_here));
      expect(rows(here, "appointments")[1]).not.toContain(esc(m.own.row.same_hour));
      // One that comes back is marked for a screen reader as well.
      const again = seenWith({ cancelled_here: [row("c", "יעל")] });
      const back = draw(own(again, { notice: refused("same_hour", ["c"]) }));
      expect(rows(back, "cancelled_here")[0]).toContain('aria-invalid="true"');
    });

    it("leads to the team, the draft or the connection where that is what is missing", () => {
      const seen = seenWith();
      expect(draw(own(seen, { notice: refused("no_team") }))).toContain(href("diary/staff"));
      expect(draw(own(seen, { notice: refused("google_unreadable") }))).toContain(
        esc(m.problems.toIntegrations),
      );
      const unchecked = draw(
        own(seen, {
          notice: {
            kind: "problem",
            problem: { status: "unchecked", items: [{ id: "x", kind: "cancel", name: null }] },
          },
        }),
      );
      expect(unchecked).toContain(href("diary/draft"));
      expect(unchecked).toContain(esc(catalogues[locale].Diary.draft.label.cancel));
    });

    it("says that it is switching, and nothing can be changed meanwhile", () => {
      const seen = seenWith({ appointments: [row("a", "רותם", { staff_id: "dana" })] });
      const out = draw(own(seen), { busy: "press" });
      expect(out).toContain(esc(m.own.pressing));
      expect(rows(out, "appointments")[0]).toMatch(/<select[^>]* disabled=""/);
    });

    it("is not offered where our diary cannot be turned on", () => {
      const out = draw(own(seenWith()), { local: false });
      expect(out).toContain(esc(m.problems.mode_refused));
      expect(button(out, m.own.press)).toBeUndefined();
    });
  });

  it.each([
    ...Object.keys(m.problems.reason).filter((one) => one !== "same_hour_here"),
    "lost",
    "too_many",
    "forbidden",
    "gone",
    "error",
  ])("has words for %s", (name) => {
    const notice =
      name === "lost"
        ? ({ kind: "lost", about: "google" } as const)
        : name in m.problems.reason
          ? refused(name as SwitchReason)
          : ({ kind: "problem", problem: { status: name as "gone" } } as const);
    const out = draw(back({}, { notice }));
    expect(out).toMatch(/<div role="alert"[^>]*><div data-slot="alert"/);
  });

  describe("back to Google", () => {
    it("says what will be copied, and that she takes messages meanwhile", () => {
      const out = draw(back({ total: 12, copied: 3, to_add: 7, to_move: 2 }));
      expect(out).toContain(esc(m.back.pause));
      expect(out).toContain(esc(m.back.carries));
      for (const text of Object.values(m.back.after)) expect(out).toContain(esc(text));
      expect(off(out, m.back.press)).toBe(false);
      // Nothing has started, so to stay is only to go away.
      expect(button(out, m.back.stay)).toBeUndefined();
      expect(out).toContain(esc(m.back.stay));
    });

    it("names what will be removed, and a cancelled one that stays because it is a series by now", () => {
      const series = copied("s", { customer_name: "שרה", booked: false, google_series: true });
      const out = draw(
        back({ removals: [copied("r", { customer_name: "רינה" })], conflicts: [series] }),
      );
      expect(out.split('data-group="removals"')[1]).toContain("רינה");
      expect(out.split('data-group="series"')[1]).toContain("שרה");
      expect(out).not.toContain("data-conflict");
      expect(off(out, m.back.press)).toBe(false);
    });

    it("asks whose word counts on a change in Google, and is off until it is said", () => {
      const conflicts = [
        copied("a"),
        copied("b", { booked: false }),
        copied("c", { google_series: true }),
      ];
      const out = draw(back({ conflicts }));
      const [moved, cancelled, series] = out.split("data-conflict").slice(1);
      expect(moved).toContain("10:00");
      expect(moved).toContain("11:00");
      expect(moved).toContain(esc(m.back.conflicts.oursMove));
      expect(cancelled).toContain(esc(m.back.conflicts.hereCancelled));
      expect(cancelled).toContain(esc(m.back.conflicts.oursRemove));
      expect(series).toContain(esc(m.back.conflicts.oursBeside));
      expect(off(out, m.back.press)).toBe(true);
      const keeps = { "event-a|1": "google", "event-b|1": "ours", "event-c|1": "ours" } as const;
      expect(off(draw(back({ conflicts }, { keeps })), m.back.press)).toBe(false);
    });

    it("shows first what the owner had not seen before the press, and marks it", () => {
      const removals = [copied("old", { customer_name: "רינה" }), copied("new")];
      const out = draw(back({ paused_at: PAUSED, removals }, { fresh: ["event-new"] }));
      expect(out.indexOf("data-unseen")).toBeLessThan(out.indexOf('data-group="removals"'));
      expect(out).toContain(esc(m.back.unseenTitle));
      const [known, unseen] = out.split('data-group="removals"')[1]!.split("<li").slice(1);
      expect(known).not.toContain(`>${esc(m.fresh)}<`);
      expect(unseen).toContain(`>${esc(m.fresh)}<`);
      // It may be pressed again: nothing is left to choose.
      expect(off(out, m.back.stopped.goOn)).toBe(false);
      const asked = draw(back({ conflicts: [copied("a")] }, { fresh: ["event-a|1"] }));
      expect(asked.split("data-conflict")[1]).toContain(`>${esc(m.fresh)}<`);
      expect(draw(back({ removals }))).not.toContain("data-unseen");
    });

    it("shows how far the copy is, and that the page may be closed", () => {
      const out = draw({ at: "copying", progress: { copied: 9, total: 12 } });
      expect(out).toMatch(/role="progressbar"[^>]*aria-valuemax="12"[^>]*aria-valuenow="9"/);
      expect(out).toContain(esc(m.back.running.close));
      expect(draw({ at: "copying", progress: null })).toContain(esc(m.back.running.starting));
    });

    it("names the bar by what it shows: a copy that runs, or one that stopped", () => {
      const bar = (out: string) => /role="progressbar" aria-label="([^"]*)"/.exec(out)![1];
      const runs = draw({ at: "copying", progress: { copied: 1, total: 12 } });
      expect(bar(runs)).toBe(esc(m.back.running.title));
      const stopped = draw(back({ paused_at: PAUSED, copied: 1, to_add: 11 }));
      expect(bar(stopped)).toBe(esc(m.back.stopped.title));
    });

    it.each([null, PAUSED])(
      "says before the press that blocked time of our diary does not go to Google (paused: %s)",
      (paused_at) => {
        const out = draw(back({ paused_at, time_off: 3 }));
        const note = out.split('data-time-off="3"')[1]!;
        expect(note.slice(0, note.indexOf("</p>"))).toContain("3");
        expect(note).toContain(
          `>${esc(paused_at === null ? m.back.press : m.back.stopped.goOn)}</button>`,
        );
        expect(draw(back({ paused_at }))).not.toContain("data-time-off");
      },
    );

    it("says of every appointment what happens to it: added, moved, waits for a choice, removed", () => {
      const view = {
        total: 10,
        copied: 1,
        to_add: 2,
        to_move: 3,
        conflicts: [
          copied("a"),
          copied("b"),
          copied("c"),
          copied("d"),
          copied("e", { booked: false }),
        ],
        removals: [5, 6, 7, 8, 9].map((one) => copied(`r${one}`)),
      };
      const items = (out: string, card: string) =>
        out
          .split(card)[1]!
          .split("list-disc")[1]!
          .split("</ul>")[0]!
          .split("<li>")
          .slice(1)
          .map((one) => one.replace(/<.*/s, ""));
      const plan = items(draw(back(view)), "data-plan");
      expect(plan).toHaveLength(5);
      // Two, one, three, four and five; Hebrew has words for one and two.
      for (const [line, count] of [
        [plan[2], "3"],
        [plan[3], "4"],
        [plan[4], "5"],
      ]) {
        expect(line).toContain(count);
      }
      const stopped = draw(back({ ...view, paused_at: PAUSED }));
      expect(items(stopped, "data-stopped")).toEqual(plan.slice(2));
      // One the owner has decided on does not wait any more.
      const keeps = { "event-a|1": "google", "event-b|1": "ours" } as const;
      expect(items(draw(back(view, { keeps })), "data-plan")[3]).not.toContain("4");
    });

    it("names the one that was not copied, with 'try again' and 'stay'", () => {
      const out = draw(
        back({ paused_at: PAUSED, copied: 11, to_add: 1 }, { failed: [copied("a")] }),
      );
      const failed = out.split("data-failed")[1]!;
      expect(failed).toContain("מיכל ברק");
      expect(failed).toContain("נועה");
      expect(out).toContain('data-progress="11/12"');
      expect(out).toContain(esc(m.back.stopped.messages));
      expect(off(out, m.back.stopped.again)).toBe(false);
      expect(button(out, m.back.stay)).toBeDefined();
      expect(out).toContain(esc(m.back.stopped.stayNote));
    });

    it("opened again in the middle: says how many are missing, and goes on", () => {
      const out = draw(back({ paused_at: PAUSED, copied: 5, to_add: 7 }));
      expect(out).toContain('data-progress="5/12"');
      expect(off(out, m.back.stopped.goOn)).toBe(false);
      expect(out).not.toContain("data-failed");
    });

    it("without Google: connect it, stop without it after a yes of its own, or stay", () => {
      const out = draw(back({ google: "none", to_add: 0, can_leave: true }));
      expect(out).toContain(esc(m.back.none.title));
      // Afterwards she takes messages; "one appointment at a time" is for a Google that is there.
      expect(out).toContain(esc(m.back.none.after));
      expect(out).not.toContain(esc(m.back.after.one));
      expect(out).toContain(href("integrations"));
      expect(button(out, m.back.leave)).toBeDefined();
      expect(button(out, m.back.press)).toBeUndefined();
      const asked = html(locale, <p>{dialog.props!.description as React.ReactNode}</p>);
      for (const text of ["messages", "old", "later"] as const) {
        expect(asked).toContain(esc(m.back.leaveDialog[text]));
      }
      const unreadable = draw(back({ google: "unreadable", paused_at: PAUSED }));
      expect(unreadable).toContain(esc(m.back.unreadable.title));
      expect(button(unreadable, m.again)).toBeDefined();
      expect(button(unreadable, m.back.stay)).toBeDefined();
    });

    it("does not offer to stop without a Google that is connected and only did not answer", () => {
      const slow = { google: "unreadable", paused_at: PAUSED, copied: 2, to_add: 0 } as const;
      const out = draw(back({ ...slow, can_leave: false }));
      expect(button(out, m.back.leave)).toBeUndefined();
      expect(out).not.toContain(esc(m.back.leaveNote));
      expect(out).toContain(esc(m.back.unreadable.connected));
      expect(button(out, m.again)).toBeDefined();
      expect(out).toContain(href("integrations"));
      expect(button(out, m.back.stay)).toBeDefined();
      // The connection itself is gone: to stop without it is open.
      const gone = draw(back({ ...slow, can_leave: true }));
      expect(button(gone, m.back.leave)).toBeDefined();
      expect(gone).not.toContain(esc(m.back.unreadable.connected));
    });

    it("the question before stopping counts those that are not in Google, and says that the others stay", () => {
      const asked = (view: Partial<BackView>) => {
        dialog.props = null;
        draw(back({ google: "none", to_add: 0, can_leave: true, ...view }));
        return html(locale, <p>{dialog.props!.description as React.ReactNode}</p>);
      };
      const some = asked({ total: 12, copied: 5, paused_at: PAUSED });
      expect(some).toMatch(/7[^0-9]*5/);
      expect(some).not.toContain("12");
      const all = asked({ total: 5, copied: 5, paused_at: PAUSED });
      expect(all).not.toContain(esc(m.back.leaveDialog.none));
      expect(asked({ total: 0 })).toContain(esc(m.back.leaveDialog.none));
    });
  });

  it("says each end, and where to go from there", () => {
    expect(draw({ at: "done", to: "own", left: false, behind: null })).toContain(
      esc(m.own.done.text),
    );
    expect(draw({ at: "done", to: "google", left: false, behind: null })).toContain(
      esc(m.back.done.text),
    );
    const left = draw({ at: "done", to: "google", left: true, behind: null });
    expect(left).toContain(esc(m.back.done.leftText));
    expect(left).not.toContain(esc(m.back.done.text));
  });

  it("in our diary: names what did not move, from the list that was pressed", () => {
    const behind = { gone: [row("g", "גילה")], not_read: [row("n", "ניצה")] };
    const out = draw({ at: "done", to: "own", left: false, behind });
    for (const [group, name, text] of [
      ["gone", "גילה", m.own.done.goneText],
      ["not_read", "ניצה", m.own.done.notReadText],
    ] as const) {
      const part = out.split(`data-group="${group}"`)[1]!;
      const list = part.slice(0, part.indexOf("</ul>"));
      for (const one of [name, "פן", "10:00", esc(text)]) expect(list).toContain(one);
    }
    expect(out).toContain(esc(m.own.done.keep));
    const none = draw({ at: "done", to: "own", left: false, behind: { gone: [], not_read: [] } });
    expect(none).not.toContain(esc(m.own.done.keep));
  });

  it("says what 'stay' left in Google, by name", () => {
    const stay = {
      left: [copied("a", { customer_name: "אורית" })],
      edited: [copied("b", { customer_name: "בתיה" })],
      unknown: [copied("c", { customer_name: "גילה" })],
    };
    const out = draw({ at: "stayed", stay, notice: null });
    for (const [group, name] of [
      ["left", "אורית"],
      ["edited", "בתיה"],
      ["unknown", "גילה"],
    ]) {
      const part = out.split(`data-group="${group}"`)[1]!;
      expect(part.slice(0, part.indexOf("</ul>"))).toContain(name);
    }
    expect(button(out, m.back.stayed.again)).toBeDefined();
    expect(out).toContain(esc(m.back.stayed.moved));
    const empty = { left: [], edited: [], unknown: [] };
    const clean = draw({ at: "stayed", stay: empty, notice: null });
    expect(clean).toContain(esc(m.back.stayed.clean));
    expect(button(clean, m.back.stayed.again)).toBeUndefined();
    expect(draw({ at: "stayed", stay: null, notice: null })).toContain(esc(m.back.stayed.unsure));
  });
});

// No DOM in these tests: what the effect after each answer does is called with stand-ins. The browser suite has the rest.
describe("where the focus goes after an answer", () => {
  const element = () => ({ focus: vi.fn(), scrollIntoView: vi.fn() });
  const page = (said: ReturnType<typeof element> | null, title = element()) => ({
    said,
    title,
    main: {
      querySelector: (what: string) => (what === "h1" ? title : said),
    } as unknown as HTMLElement,
  });
  const at = (tagName: string) => ({ tagName }) as Element;

  it("a list that changed is seen first, also when the button is on again and has the focus", () => {
    const { main, said } = page(element());
    focusSaid(main, at("BUTTON"), true);
    expect(said!.focus).toHaveBeenCalledTimes(1);
    expect(said!.scrollIntoView).toHaveBeenCalledTimes(1);
  });

  it("anything else takes the focus only when it has no place, and the title when nothing is said", () => {
    const { main, said } = page(element());
    focusSaid(main, at("BUTTON"), false);
    expect(said!.focus).not.toHaveBeenCalled();
    focusSaid(main, at("BODY"), false);
    expect(said!.focus).toHaveBeenCalledTimes(1);
    const empty = page(null);
    focusSaid(empty.main, at("BODY"), false);
    expect(empty.title.focus).toHaveBeenCalledTimes(1);
  });

  it("is a must for what the owner had not seen, both ways", () => {
    expect(mustSee(own(seenWith(), { changed: true }))).toBe(true);
    expect(mustSee(own(seenWith()))).toBe(false);
    expect(mustSee(back({}, { fresh: ["event-r"] }))).toBe(true);
    expect(mustSee(back())).toBe(false);
  });
});
