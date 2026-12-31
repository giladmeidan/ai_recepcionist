import { describe, expect, it } from "vitest";
import type { Gate, GateId } from "../api/snapshots";
import { bookingOf, doneCount, goLiveSteps, type GoLive } from "./go-live";
import { DEFAULTS } from "./receptionist-configuration";

const IDS: GateId[] = [
  "document",
  "critical_facts",
  "critical_conflicts",
  "handoff",
  "calendar",
  "whatsapp",
  "simulation",
];
// Every condition passed but the named ones, each with its items.
const gates = (failing: Partial<Record<GateId, string[]>> = {}): Gate[] =>
  IDS.map((id) => ({ id, passed: !(id in failing), items: failing[id] ?? [], apart: [] }));

const data = (over: Partial<GoLive> = {}): GoLive => ({
  published: false,
  setup: "ready",
  gates: gates(),
  whatsapp: "connected",
  calendar: "google",
  booking: true,
  ...over,
});
const states = (over: Partial<GoLive> = {}) =>
  goLiveSteps(data(over)).map((step) => `${step.id}:${step.state}`);
const stateOf = (id: string, over: Partial<GoLive>) =>
  goLiveSteps(data(over)).find((step) => step.id === id)?.state;

describe("goLiveSteps", () => {
  it("a new business: nothing is done, the question is asked, and no calendar yet", () => {
    const over: Partial<GoLive> = {
      setup: "created",
      gates: gates({
        document: ["no_services"],
        critical_facts: ["location.city"],
        simulation: ["simulation_missing"],
      }),
      whatsapp: "not_connected",
      calendar: "google_none",
      booking: "undecided",
    };
    expect(states(over)).toEqual([
      "brain:open",
      "booking:open",
      "whatsapp:open",
      "simulation:open",
      "publish:open",
    ]);
    expect(doneCount(goLiveSteps(data(over)))).toBe(0);
  });

  it("everything done but the publish, which is ready", () => {
    expect(states()).toEqual([
      "brain:done",
      "booking:done",
      "calendar:done",
      "whatsapp:done",
      "simulation:done",
      "publish:open",
    ]);
    expect(goLiveSteps(data()).at(-1)).toMatchObject({ ready: true });
  });

  it.each([
    [{ gates: gates({ simulation: ["simulation_missing"] }) }],
    // The two that are no step of their own while they pass still hold the publish.
    [{ gates: gates({ whatsapp: ["whatsapp_needs_reconnect"] }) }],
    [{ gates: null }],
    [{ gates: [] }],
  ])("the publish is not said to be ready (%#)", (over) => {
    expect(goLiveSteps(data(over)).at(-1)).toMatchObject({ id: "publish", ready: false });
  });

  it.each([
    [{ document: ["document_too_large"] }, "document"],
    [{ critical_conflicts: ["hours.sunday"] }, "critical_conflicts"],
    [
      { document: ["no_services"], critical_conflicts: ["x"], critical_facts: ["y"] },
      "critical_facts",
    ],
  ] as const)("the Brain is not filled while %j fails", (failing, first) => {
    const step = goLiveSteps(data({ gates: gates(failing as never) }))[0]!;
    expect(step).toMatchObject({ id: "brain", state: "open", gate: { id: first } });
  });

  it("handing over is a step only when its condition fails, right after the Brain", () => {
    expect(states({ gates: gates({ handoff: ["handoff_off"] }) }).slice(0, 2)).toEqual([
      "brain:done",
      "handoff:open",
    ]);
  });

  it.each([
    [false, "booking:done", false],
    [true, "booking:done", true],
    ["undecided", "booking:open", false],
    [null, "booking:unknown", false],
  ] as const)("booking %s: %s, a calendar step: %s", (booking, said, calendar) => {
    const out = states({ booking });
    expect(out).toContain(said);
    expect(out.some((one) => one.startsWith("calendar"))).toBe(calendar);
  });

  it.each([
    ["google", "done"],
    ["demo", "done"],
    ["own", "done"],
    ["google_none", "open"],
    ["google_reconnect", "open"],
    [null, "unknown"],
  ] as const)("calendar %s: %s", (calendar, state) => {
    expect(stateOf("calendar", { calendar })).toBe(state);
  });

  it.each([
    ["connected", "done"],
    ["simulator", "done"],
    ["not_connected", "open"],
    ["needs_reconnect", "open"],
    [null, "unknown"],
  ] as const)("WhatsApp %s: %s", (whatsapp, state) => {
    expect(stateOf("whatsapp", { whatsapp })).toBe(state);
  });

  it.each([
    ["calendar", { calendar: "own" }, ["calendar_needs_reconnect"]],
    ["whatsapp", { whatsapp: "simulator" }, ["whatsapp_needs_reconnect"]],
    ["whatsapp", { whatsapp: null }, ["whatsapp_needs_reconnect"]],
  ] as const)("%s is open while its condition holds the publish, with %j", (id, over, items) => {
    expect(stateOf(id, { ...over, gates: gates({ [id]: [...items] }) })).toBe("open");
  });

  it("a simulation that runs is running, one that failed is open", () => {
    expect(stateOf("simulation", { gates: gates({ simulation: ["simulation_running"] }) })).toBe(
      "running",
    );
    expect(
      stateOf("simulation", { gates: gates({ simulation: ["simulation_below_mark:3/10"] }) }),
    ).toBe("open");
  });

  it("conditions that could not be read, or that the server did not name, are never done", () => {
    for (const none of [null, []]) {
      expect(stateOf("brain", { gates: none })).toBe("unknown");
      expect(stateOf("simulation", { gates: none })).toBe("unknown");
    }
    const partly = gates().filter((gate) => gate.id !== "critical_conflicts");
    expect(stateOf("brain", { gates: partly })).toBe("unknown");
    expect(stateOf("publish", { published: null })).toBe("unknown");
  });

  it("live: what publishing asked for stays done whatever changed since, and an unchosen booking is not asked", () => {
    const over = {
      published: { version: 3 },
      gates: gates({ critical_facts: ["x"], handoff: ["handoff_off"], simulation: ["y"] }),
      whatsapp: "not_connected",
      booking: "undecided",
    } as const;
    expect(states(over)).toEqual([
      "brain:done",
      "whatsapp:open",
      "simulation:done",
      "publish:done",
    ]);
  });
});

describe("bookingOf", () => {
  it.each([
    [undefined, "undecided"],
    [null, "undecided"],
    [DEFAULTS, false],
    [{ ...DEFAULTS, book: true }, true],
  ])("%#", (configuration, booking) => {
    expect(bookingOf({ configuration } as never)).toBe(booking);
  });
});
