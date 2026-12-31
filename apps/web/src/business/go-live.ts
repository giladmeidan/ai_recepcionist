// What is left until customers get answers (T365): the one list that "סקירה" and the setup's last chapter both draw. It
// repeats no rule: the publish conditions are the server's (`snapshots/gates.py`), the rest is what is connected and
// what the owner chose. Plain functions: no React, no server code.
import type { Brain } from "../api/brain";
import type { Gate, GateId } from "../api/snapshots";
import type { OnboardingState } from "../setup/view";
import type { CalendarState, WhatsappState } from "./overview";
import { simulationRunning } from "./publish-state";

// Whether she books: what was chosen, or that nothing ever was (the defaults do not book, and nobody said so).
export type Booking = boolean | "undecided";

export const bookingOf = (brain: Pick<Brain, "configuration">): Booking =>
  brain.configuration?.book ?? "undecided";

// In every field a null is a read that did not come.
export type GoLive = {
  published: { version: number } | false | null;
  setup: OnboardingState | null;
  gates: Gate[] | null;
  whatsapp: WhatsappState | null;
  calendar: CalendarState | null;
  booking: Booking | null;
};

export type StepState = "done" | "open" | "running" | "unknown";
export type Step =
  // `gate`: the condition that stops it, the first one when several do.
  | { id: "brain" | "handoff" | "simulation"; state: StepState; gate: Gate | null }
  | { id: "booking"; state: StepState; booking: Booking | null }
  | { id: "calendar"; state: StepState; calendar: CalendarState | null; gate: Gate | null }
  | { id: "whatsapp"; state: StepState; whatsapp: WhatsappState | null; gate: Gate | null }
  // `ready`: every condition passed, so nothing but the publish itself is left.
  | { id: "publish"; state: StepState; ready: boolean };

// The conditions of the first step, the one a person can do most about first.
const BRAIN_GATES: readonly GateId[] = ["critical_facts", "critical_conflicts", "document"];

const HAS_CALENDAR: readonly CalendarState[] = ["google", "demo", "own"];

const fromState = <T>(value: T | null, done: (value: T) => boolean): StepState =>
  value === null ? "unknown" : done(value) ? "done" : "open";

export function goLiveSteps(data: GoLive): Step[] {
  const { published, gates, whatsapp, calendar, booking } = data;
  // Once a version is live she met every condition: what changed since is "פרסום"'s, and nothing here is open again.
  const live = published !== null && published !== false;

  const conditions = (id: "brain" | "handoff" | "simulation", ids: readonly GateId[]): Step => {
    if (live) return { id, state: "done", gate: null };
    // A condition the server did not name is not known, never passed.
    const found = ids.map((one) => gates?.find((gate) => gate.id === one));
    const failed = found.find((gate) => gate !== undefined && !gate.passed) ?? null;
    if (failed !== null) {
      return { id, state: simulationRunning(failed) ? "running" : "open", gate: failed };
    }
    return { id, state: found.includes(undefined) ? "unknown" : "done", gate: null };
  };

  // A connection whose condition fails is open whatever else is connected: the server holds the publish for it (our diary is
  // on, and the Google Calendar beside it needs reconnecting).
  const refused = (id: "calendar" | "whatsapp") =>
    gates?.find((gate) => gate.id === id && !gate.passed) ?? null;

  const steps: Step[] = [conditions("brain", BRAIN_GATES)];
  // Handing over is on from the start, so it is a step only for who switched it off.
  const handoff = conditions("handoff", ["handoff"]);
  if (handoff.state === "open") steps.push(handoff);
  // Live with nothing chosen: she answers without booking, and nothing waits for that choice.
  if (!(live && booking === "undecided")) {
    steps.push({
      id: "booking",
      state: fromState(booking, (chosen) => chosen !== "undecided"),
      booking,
    });
  }
  if (booking === true) {
    const gate = refused("calendar");
    steps.push({
      id: "calendar",
      state: gate ? "open" : fromState(calendar, (one) => HAS_CALENDAR.includes(one)),
      calendar,
      gate,
    });
  }
  const number = refused("whatsapp");
  steps.push(
    {
      id: "whatsapp",
      state: number
        ? "open"
        : fromState(whatsapp, (one) => one === "connected" || one === "simulator"),
      whatsapp,
      gate: number,
    },
    conditions("simulation", ["simulation"]),
    {
      id: "publish",
      state: fromState(published, () => live),
      ready: gates !== null && gates.length > 0 && gates.every((gate) => gate.passed),
    },
  );
  return steps;
}

export const doneCount = (steps: readonly Step[]): number =>
  steps.filter((step) => step.state === "done").length;
