// The person's form of the staff screen (T348): what is typed, the request it becomes, and what is wrong with it.
// Shared by the client form and the server action, so no server import. The API checks every field again.
import type { components } from "@aibos/api-contracts";
import { parseBusinessId } from "./id";

type Schemas = components["schemas"];

// One weekday as it is typed. A break is two times inside the day's hours; at most one (the API's rule).
export type DayDraft = {
  on: boolean;
  from: string;
  to: string;
  breakFrom: string;
  breakTo: string;
};
// `days` is seven entries, Sunday first (the API's weekday 0).
export type StaffDraft = { name: string; serviceIds: string[]; days: DayDraft[] };
// What the form does not show and keeps as it was.
export type Kept = Pick<Schemas["StaffView"], "is_active" | "employee_id">;

export const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6] as const;
const OFF: DayDraft = { on: false, from: "", to: "", breakFrom: "", breakTo: "" };

export function draftOf(person: Schemas["StaffView"] | null): StaffDraft {
  return {
    name: person?.name ?? "",
    serviceIds: person?.service_ids ?? [],
    days: WEEKDAYS.map((weekday) => {
      const shifts = (person?.hours ?? [])
        .filter((shift) => shift.weekday === weekday)
        .sort((a, b) => a.starts_at.localeCompare(b.starts_at));
      const [first, second] = shifts;
      if (first === undefined) return OFF;
      return {
        on: true,
        from: first.starts_at,
        to: (second ?? first).ends_at,
        breakFrom: second ? first.ends_at : "",
        breakTo: second ? second.starts_at : "",
      };
    }),
  };
}

export function draftFromForm(form: FormData): StaffDraft {
  const text = (name: string) => {
    const value = form.get(name);
    return typeof value === "string" ? value : "";
  };
  return {
    name: text("name"),
    serviceIds: form.getAll("service").flatMap((value) => parseBusinessId(value) ?? []),
    days: WEEKDAYS.map((weekday) =>
      form.get(`on-${weekday}`) === null
        ? OFF
        : {
            on: true,
            from: text(`from-${weekday}`),
            to: text(`to-${weekday}`),
            breakFrom: text(`break-from-${weekday}`),
            breakTo: text(`break-to-${weekday}`),
          },
    ),
  };
}

function shifts(days: DayDraft[]): Schemas["Shift"][] {
  return days.flatMap((day, weekday) => {
    if (!day.on) return [];
    if (day.breakFrom === "" && day.breakTo === "") {
      return [{ weekday, starts_at: day.from, ends_at: day.to }];
    }
    return [
      { weekday, starts_at: day.from, ends_at: day.breakFrom },
      { weekday, starts_at: day.breakTo, ends_at: day.to },
    ];
  });
}

// The whole person: the API replaces the treatments and the hours with what is sent.
export function staffRequest(draft: StaffDraft, kept: Kept | null): Schemas["StaffRequest"] {
  return {
    name: draft.name,
    is_active: kept?.is_active ?? true,
    employee_id: kept?.employee_id ?? null,
    service_ids: draft.serviceIds,
    hours: shifts(draft.days),
  };
}

// Keys of `Diary.form.problems`, by field: `name`, `services`, `day-<weekday>`.
export type Problem =
  | "nameRequired"
  | "timesRequired"
  | "timesOrder"
  | "breakBoth"
  | "breakInside"
  | "serviceGone"
  | "refused";
export type Problems = Record<string, Problem>;

function dayProblem({ from, to, breakFrom, breakTo }: DayDraft): Problem | null {
  // "HH:MM" sorts as text.
  if (from === "" || to === "") return "timesRequired";
  if (from >= to) return "timesOrder";
  if (breakFrom === "" && breakTo === "") return null;
  if (breakFrom === "" || breakTo === "") return "breakBoth";
  return from < breakFrom && breakFrom < breakTo && breakTo < to ? null : "breakInside";
}

export function checkDraft(draft: StaffDraft): Problems {
  const problems: Problems = {};
  if (draft.name.trim() === "") problems.name = "nameRequired";
  draft.days.forEach((day, weekday) => {
    const problem = day.on ? dayProblem(day) : null;
    if (problem) problems[`day-${weekday}`] = problem;
  });
  return problems;
}

// The places of the API's 422 (`name`, `hours.2.ends_at`) as fields of the form. A place it does not have is left out,
// and the form then says so at its foot.
export function problemsOfRefusal(fields: string[], draft: StaffDraft): Problems {
  const sent = shifts(draft.days);
  const problems: Problems = {};
  for (const field of fields) {
    const [head, index] = field.split(".");
    if (head === "name") problems.name = "refused";
    // The API refuses the treatments a form sends for one reason: one is no longer in the Brain.
    if (head === "service_ids") problems.services = "serviceGone";
    const shift = head === "hours" && index !== undefined ? sent[Number(index)] : undefined;
    if (shift) problems[`day-${shift.weekday}`] = "refused";
  }
  return problems;
}
