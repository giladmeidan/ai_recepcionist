import type { FormProblem } from "./details-actions";

// The receptionist's settings page has two forms and one Save (T301, the owner's decision of 2026-12-10): what she
// may do (`configuration`) and how she speaks (`preferences`). Each is still saved by its own action and its own PUT
// (the Brain replaces a whole row), so this file is only the rules of the page's Save: which parts it sends, and what
// the page says of each one after. A part that was not changed is not sent, so it makes no change of its own and
// no undo; a part that failed is said plainly and keeps what was typed; two parts are never reported as one save.

export const PARTS = ["configuration", "preferences"] as const;
export type Part = (typeof PARTS)[number];

// What a part reports to the page.
export type PartReport = {
  unsaved: boolean;
  pending: boolean;
  // Its form's last answer (`SaveState`, as much of it as the page needs).
  answer: Answer;
};
export type Answer =
  | { status: "idle" }
  | { status: "saved"; change?: string }
  | { status: "refused"; problem: FormProblem | null };

export type Reports = Record<Part, PartReport>;

export const IDLE: PartReport = { unsaved: false, pending: false, answer: { status: "idle" } };

// The parts a click on Save sends: the ones with something typed and not saved, in the page's order.
export function partsToSave(reports: Reports): Part[] {
  return PARTS.filter((part) => reports[part].unsaved);
}

// Save is there to press when something is typed and not saved and nothing is being saved already.
export function canSave(reports: Reports): boolean {
  return partsToSave(reports).length > 0 && !PARTS.some((part) => reports[part].pending);
}

// What the page says of one part after the last click.
export type Line =
  | {
      kind: "saved";
      part: Part;
      // Said with the part's name: more than one part was sent, so a bare "saved" would not say which.
      named: boolean;
      change: string | null;
      undone: boolean;
    }
  | { kind: "notSaved"; part: Part; problem: FormProblem | null };

// The click that is being told of: the parts it sent, and what each one's form had answered before it (a form's answer
// is a new object every time, so an answer that is still that one is not an answer to this click).
export type Round = { parts: readonly Part[]; before: Partial<Record<Part, Answer>> };

// The lines for the parts of the last click, once all of them have answered. Nothing while one is still running or
// has not answered yet, so an answer of an earlier Save is never shown as this one's. `undone` is the change of each
// part that was undone from the page.
export function lines(
  round: Round,
  reports: Reports,
  undone: Partial<Record<Part, string>>,
): Line[] {
  const { parts } = round;
  if (parts.some((part) => reports[part].pending || reports[part].answer === round.before[part])) {
    return [];
  }
  const out: Line[] = [];
  for (const part of parts) {
    const { answer } = reports[part];
    if (answer.status === "saved") {
      const change = answer.change ?? null;
      out.push({
        kind: "saved",
        part,
        named: parts.length > 1,
        change,
        undone: change !== null && undone[part] === change,
      });
    } else if (answer.status === "refused") {
      out.push({ kind: "notSaved", part, problem: answer.problem });
    }
  }
  return out;
}
