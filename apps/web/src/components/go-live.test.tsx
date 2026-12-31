// The go-live checklist (T365), rendered to markup in both languages: what each step says and where it leads, for each
// role. Which steps there are is `business/go-live.test.ts`; the answer, the focus and the redraw are proven in the browser
// (`tests/e2e/go-live.spec.ts`).
import { describe, expect, it, vi } from "vitest";
import type { Gate, GateId } from "../api/snapshots";
import type { GoLive } from "../business/go-live";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import { GoLiveChecklist } from "./go-live";

vi.mock("../business/go-live-actions", () => ({
  answerBookingAction: vi.fn(),
  readGoLiveAction: vi.fn(),
}));

const gates = (failing: Partial<Record<GateId, string[]>> = {}): Gate[] =>
  (
    [
      "document",
      "critical_facts",
      "critical_conflicts",
      "handoff",
      "calendar",
      "whatsapp",
      "simulation",
    ] as const
  ).map((id) => ({ id, passed: !(id in failing), items: failing[id] ?? [], apart: [] }));

const DATA: GoLive = {
  published: false,
  setup: "discovery",
  gates: gates(),
  whatsapp: "connected",
  calendar: "google",
  booking: true,
};

describe.each(["he", "en"] as const)("GoLiveChecklist in %s", (locale) => {
  const m = catalogues[locale];
  const g = m.GoLive;
  const at = (path: string) => `${locale === "he" ? "" : "/en"}/businesses/${ID}${path}`;
  const draw = (
    over: Partial<GoLive> = {},
    who: { writes?: boolean; publishes?: boolean; inSetup?: boolean } = {},
  ) =>
    html(
      locale,
      <GoLiveChecklist
        businessId={ID}
        data={{ ...DATA, ...over }}
        writes
        publishes
        onAnswered={() => undefined}
        {...who}
      />,
    );
  const row = (out: string, id: string) =>
    new RegExp(`<li data-step="${id}".*?</li>`, "s").exec(out)?.[0] ?? "";
  const hrefs = (part: string) => [...part.matchAll(/<a href="([^"]*)"/g)].map((a) => a[1]);
  const primaries = (out: string) =>
    [...out.matchAll(/<a href="([^"]*)" class="([^"]*)"/g)]
      .filter((a) => a[2]!.split(" ").includes("bg-primary"))
      .map((a) => a[1]);

  it.each([
    [{ setup: "created" }, { critical_facts: ["a"] }, {}, g.brain.start, "/setup"],
    [{}, { critical_facts: ["a"] }, {}, null, "/setup"],
    [{}, { critical_conflicts: ["a"] }, {}, g.brain.conflicts, "/details?view=suggestions"],
    [
      {},
      { document: ["document_too_large"] },
      {},
      m.Publish.gates.document.document_too_large,
      "/details",
    ],
  ] as const)("the Brain, %j with %j", (over, failing, who, line, path) => {
    const out = draw({ ...over, gates: gates(failing as never) }, who);
    const brain = row(out, "brain");
    expect(brain).toContain(esc(g.brain.title));
    if (line !== null) expect(brain).toContain(esc(line));
    expect(hrefs(brain)).toEqual([at(path)]);
    // It is the first open step: the page's one primary button.
    expect(primaries(out)).toEqual([at(path)]);
  });

  it("says how many important details are missing, and in the setup leads to the list below", () => {
    const failing = gates({ critical_facts: ["a", "b", "c"] });
    const out = row(draw({ gates: failing }, { inSetup: true }), "brain");
    expect(out).toContain(
      locale === "he" ? "חסרים 3 פרטים חשובים." : "3 important details are missing.",
    );
    expect(hrefs(out)).toEqual(["#setup-missing"]);
  });

  it.each([
    [{ gates: gates({ handoff: ["handoff_off"] }) }, "handoff", "/receptionist"],
    [{ calendar: "google_none" }, "calendar", "/integrations"],
    [{ calendar: "google_reconnect" }, "calendar", "/integrations"],
    [{ whatsapp: "not_connected" }, "whatsapp", "/integrations"],
    [{ whatsapp: "needs_reconnect" }, "whatsapp", "/integrations"],
    [{ gates: gates({ simulation: ["simulation_stale"] }) }, "simulation", "/simulation"],
    [{ gates: gates({ simulation: ["simulation_running"] }) }, "simulation", "/simulation"],
    [{}, "publish", "/publish"],
  ] as const)("%#: the open step %s leads to its page", (over, id, path) => {
    const step = row(draw(over as Partial<GoLive>), id);
    expect(step).toContain(esc(g[id].title));
    expect(hrefs(step)).toEqual([at(path)]);
  });

  it("our diary with a Google Calendar to reconnect: the condition's own words, and the way to it", () => {
    const failing = gates({ calendar: ["calendar_needs_reconnect"] });
    const out = row(draw({ calendar: "own", gates: failing }), "calendar");
    expect(out).toContain(esc(m.Publish.gates.calendar.items.calendar_needs_reconnect));
    expect(hrefs(out)).toEqual([at("/integrations")]);
  });

  it("the simulation says what the server said of it", () => {
    const out = draw({ gates: gates({ simulation: ["simulation_below_mark:3/10"] }) });
    const words = m.Publish.gates.simulation.items.simulation_below_mark;
    const said = words.replace("{passed}", "3").replace("{total}", "10");
    expect(row(out, "simulation")).toContain(esc(said));
  });

  it("asks whether she books, with two buttons and no link; then says what was chosen, with the way to change it", () => {
    const asked = row(draw({ booking: "undecided" }), "booking");
    expect(asked).toContain(esc(g.booking.ask));
    expect(asked.match(/<button\b/g)).toHaveLength(2);
    expect(hrefs(asked)).toEqual([]);
    for (const [booking, words] of [
      [true, g.booking.on],
      [false, g.booking.off],
    ] as const) {
      const said = row(draw({ booking }), "booking");
      expect(said).toContain(esc(words));
      expect(said).not.toContain("<button");
      expect(hrefs(said)).toEqual([at("/receptionist")]);
    }
  });

  it("while the question is open no later step is the primary one", () => {
    expect(primaries(draw({ booking: "undecided" }))).toEqual([]);
    expect(primaries(draw())).toEqual([at("/publish")]);
  });

  it("counts what is done, and says each step's state in words", () => {
    const out = draw();
    expect(out).toContain(locale === "he" ? "הושלמו 5 שלבים מתוך 6" : "5 of 6 steps done");
    expect(row(out, "brain")).toContain(`: ${g.state.done}</span>`);
    expect(row(out, "publish")).toContain(`: ${g.state.open}</span>`);
    expect(row(out, "publish")).toContain(esc(g.publish.ready));
    expect(row(draw({ gates: gates({ simulation: ["x"] }) }), "publish")).toContain(
      esc(g.publish.conditions),
    );
  });

  it("what could not be read says so, with nothing to press", () => {
    const out = draw({ gates: null, whatsapp: null, booking: null });
    for (const id of ["brain", "booking", "whatsapp", "simulation"]) {
      expect(row(out, id)).toContain(esc(g.unknown));
      expect(row(out, id)).not.toMatch(/<a |<button/);
    }
  });

  it("an operator and a viewer read it: no link, no question", () => {
    const out = draw(
      { booking: "undecided", gates: gates({ critical_facts: ["a"] }) },
      { writes: false, publishes: false },
    );
    expect(out).toContain(esc(g.readOnly));
    expect(out).toContain(esc(g.booking.undecided));
    expect(out).not.toMatch(/<a |<button/);
  });

  it("an administrator is told that only the owner publishes", () => {
    const publish = row(draw({}, { publishes: false }), "publish");
    expect(publish).toContain(esc(m.Publish.ownerOnly));
    expect(hrefs(publish)).toEqual([]);
  });

  it("live: the version, and nothing to press but the way to change booking", () => {
    const out = draw({ published: { version: 3 } });
    expect(row(out, "publish")).toContain(esc(g.publish.version.replace("{version}", "3")));
    expect(hrefs(out)).toEqual([at("/receptionist")]);
    expect(primaries(out)).toEqual([]);
  });
});
