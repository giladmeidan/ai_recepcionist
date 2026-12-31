// The draft of our diary (T351): what a press sends, the weekly form of an item's hours, "the same as the salon's
// hours", the rules a confirm will write and the names of the open items. Shared by the screen and the server
// actions, so no server import. The API checks every value again.
import type { components } from "@aibos/api-contracts";
import type { StaffView } from "../api/diary";
import type { DraftStatus, DraftView } from "../api/diary-draft";
import { draftOf, staffRequest, WEEKDAYS, type DayDraft } from "./diary-form";
import {
  planOf,
  RULE_KEYS,
  rulesOf,
  suggestedMinutes,
  type Rules,
  type RuleKey,
  type RuleValue,
  type Service,
  type Template,
} from "./diary-settings";

type Schemas = components["schemas"];
export type DraftShift = Schemas["DraftShift"];
export type ItemKind = Schemas["ItemKind"];

// The first template that suits the business's category (none for "other"), with its minutes for the treatments
// that have no length: T350's matching, the one place that reads a treatment's words.
export function draftRequestOf(
  category: Schemas["Category"],
  templates: Template[],
  services: Service[],
): Schemas["DraftRequest"] {
  const template =
    category === "other" ? undefined : templates.find((one) => one.suits.includes(category));
  if (template === undefined) return { template: null, lengths: [] };
  const lengths = services.flatMap(({ id, name, duration }) => {
    const minutes = duration === null ? suggestedMinutes(name, template.treatments) : null;
    return minutes === null ? [] : [{ service_id: id, minutes }];
  });
  return { template: template.id, lengths };
}

// What the staff screen links to (T351): the open draft, a new one while the Brain names somebody the diary does not
// have, or nothing. "Has" is the API's own test (`in_the_diary`): by the link, or by the name of somebody linked to
// nobody in the Brain.
export function staffFill(
  status: DraftStatus | null,
  employees: { id: string; name: string }[],
  staff: Pick<StaffView, "name" | "employee_id">[],
): "start" | "open" | null {
  if (status === null || !status.allowed || status.state === "confirmed") return null;
  if (status.state === "open") return "open";
  const plain = (name: string) => name.trim().split(/\s+/).join(" ").toLowerCase();
  const known = new Set(employees.map((one) => one.id));
  const linked = new Set(staff.map((one) => one.employee_id));
  const names = new Set(
    staff
      .filter((one) => !one.employee_id || !known.has(one.employee_id))
      .map((one) => plain(one.name)),
  );
  return employees.some((one) => !linked.has(one.id) && !names.has(plain(one.name)))
    ? "start"
    : null;
}

// --- hours ---

// The form's seven days from an item's shifts: a day nobody gave times for is ticked, with empty times.
export function daysOfShifts(shifts: DraftShift[]): DayDraft[] {
  const hours = shifts.map((shift) => ({
    weekday: shift.weekday,
    starts_at: shift.starts_at ?? "",
    ends_at: shift.ends_at ?? "",
  }));
  return draftOf({ name: "", service_ids: [], hours } as unknown as Schemas["StaffView"]).days;
}

export const shiftsOfDays = (days: DayDraft[]) =>
  staffRequest({ name: "", serviceIds: [], days }, null).hours ?? [];

// The salon's week from the Brain: the open weekdays and their hours. A closed or unknown day is not there.
export type Week = Partial<Record<number, Omit<DayDraft, "on">>>;

export function weekOf(entries: Schemas["HoursEntry"][]): Week {
  const clock = (value: string | null | undefined) => value?.slice(0, 5) ?? "";
  const week: Week = {};
  for (const one of entries) {
    if (one.weekday === null || one.weekday === undefined || one.on_date || one.is_closed) continue;
    if (!one.opens_at || !one.closes_at) continue;
    week[one.weekday] = {
      from: clock(one.opens_at),
      to: clock(one.closes_at),
      breakFrom: clock(one.break_starts_at),
      breakTo: clock(one.break_ends_at),
    };
  }
  return week;
}

// "The same as the salon's hours": a ticked day with no times gets the salon's, except a day only a part of which
// was said and a day the salon is closed, which stay for the owner (`skipped`). With no day ticked, every open day.
export function fillSalonHours(
  days: DayDraft[],
  partOfDay: number[],
  week: Week,
): { days: DayDraft[]; skipped: number[] } {
  const none = days.every((day) => !day.on);
  const skipped: number[] = [];
  const filled = WEEKDAYS.map((weekday) => {
    const day = days[weekday]!;
    const open = week[weekday];
    if (none) return open ? { on: true, ...open } : day;
    if (!day.on || day.from !== "" || day.to !== "") return day;
    if (partOfDay.includes(weekday) || open === undefined) {
      skipped.push(weekday);
      return day;
    }
    return { on: true, ...open };
  });
  return { days: filled, skipped };
}

export type DayGroup = { weekdays: number[]; times: [string, string][]; part: boolean };

// The days with the same times together, in the week's order of each group's first day.
export function groupDays(shifts: DraftShift[]): DayGroup[] {
  const groups = new Map<string, DayGroup>();
  for (const weekday of WEEKDAYS) {
    const own = shifts.filter((shift) => shift.weekday === weekday);
    if (own.length === 0) continue;
    const times = own.flatMap(({ starts_at, ends_at }): [string, string][] =>
      starts_at && ends_at ? [[starts_at.slice(0, 5), ends_at.slice(0, 5)]] : [],
    );
    const part = own.some((shift) => shift.part_of_day);
    const key = JSON.stringify([times, part]);
    const group = groups.get(key) ?? { weekdays: [], times, part };
    group.weekdays.push(weekday);
    groups.set(key, group);
  }
  return [...groups.values()];
}

// --- the cancel limit ---

// The editor takes hours, as the owner says it; the API takes minutes.
export const cancelHoursText = (minutes: number | null) =>
  minutes === null ? "" : String(Number((minutes / 60).toFixed(2)));

export function cancelMinutesOf(text: string): number | null {
  const hours = text.trim() === "" ? NaN : Number(text);
  return hours >= 0 && hours <= 336 ? Math.round(hours * 60) : null;
}

// --- the rules ---

export type RuleRow = {
  key: RuleKey;
  value: RuleValue;
  // Where the value a confirm leaves comes from: the template, the checked cancel item, the owner's own setting that
  // stays, or (with no template) what is there now.
  from: "template" | "cancel" | "kept" | "current";
};

// As the API's `merge_rules`: with no template chosen yet, the draft's template where the owner set no rule; a chosen
// one changes nothing. Then the cancel limit, never over the owner's own.
export function draftRules(
  template: Template | null,
  stored: Rules,
  templates: Template[],
  defaults: Rules,
  cancel: number | null,
): RuleRow[] {
  const own = stored.template !== null;
  const plan = template && !own ? planOf(template, stored, templates, defaults, []) : null;
  const chosen = templates.find((one) => one.id === stored.template);
  const before = chosen === undefined ? defaults : rulesOf(chosen.rules);
  return RULE_KEYS.map((key) => {
    if (key === "cancel_until_minutes" && cancel !== null) {
      return stored[key] === before[key]
        ? { key, value: cancel, from: "cancel" }
        : { key, value: stored[key], from: "kept" };
    }
    if (plan === null) return { key, value: stored[key], from: own ? "kept" : "current" };
    const kept = plan.kept.some((one) => one.key === key);
    return { key, value: plan.rules[key], from: kept ? "kept" : "template" };
  });
}

// --- the open items ---

export type OpenName = { id: string; kind: ItemKind; name: string | null };

// An item's id is its kind, or its kind and the person or treatment it is about.
export function openNames(view: DraftView, ids: string[]): OpenName[] {
  return ids.map((id) => {
    const [kind, subject] = id.split(":") as [ItemKind, string | undefined];
    const name =
      kind === "length"
        ? view.treatments.find((one) => one.service_id === subject)?.name
        : view.people.find((one) => one.employee_id === subject)?.name;
    return { id, kind, name: name ?? null };
  });
}
