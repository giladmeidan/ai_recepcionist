// The switch between Google Calendar and our own diary as the owner decides it (T354): what the page holds, what it
// sends, and the steps of the copy back. Shared by the page and its actions, so no server import. The API checks every
// choice again.
import type {
  BackAppointment,
  BackChoice,
  BackStay,
  BackStep,
  BackView,
  SwitchAppointment,
  SwitchEvent,
  SwitchList,
  SwitchPress,
  SwitchReason,
} from "../api/diary-switch";
import type { OpenName } from "./diary-draft";

// An appointment as the page shows it. The phone stays on the server.
export type SwitchRow = Omit<SwitchAppointment, "phone">;
type Rows = "appointments" | "removed" | "cancelled_here" | "gone" | "not_read";
export type Seen = Omit<SwitchList, Rows> & Record<Rows, SwitchRow[]>;
export type Person = { id: string; name: string };

export type SwitchProblem =
  | { status: "refused"; reason: SwitchReason; ids: string[] }
  | { status: "unchecked"; items: OpenName[] }
  | { status: "mode_refused" | "too_many" | "forbidden" | "gone" | "error" }
  // No answer: whether it was done is not known until the state is read again.
  | { status: "unavailable" };

// What stands now. Which of the two it is depends on the calendar in use.
export type Loaded =
  | { status: "to_own"; seen: Seen; people: Person[] }
  | { status: "back"; view: BackView }
  | SwitchProblem;

const row = (one: SwitchAppointment): SwitchRow => {
  const rest: Partial<SwitchAppointment> = { ...one };
  delete rest.phone;
  return rest as SwitchRow;
};
export const seenOf = (list: SwitchList): Seen => ({
  ...list,
  appointments: list.appointments.map(row),
  removed: list.removed.map(row),
  cancelled_here: list.cancelled_here.map(row),
  gone: list.gone.map(row),
  not_read: list.not_read.map(row),
});

// --- to our diary ---

// What the owner chose, by the id of an appointment and the key of an event. A person's id, or: "" for nobody chosen
// yet (`people`) and for one that stays cancelled (`back`); "everyone" and "nobody" for an event.
export type Choices = {
  people: Record<string, string>;
  back: Record<string, string>;
  events: Record<string, string>;
};
export const EVERYONE = "everyone";
export const NOBODY = "nobody";

// The choices a list starts with, over those made on an earlier one: an old choice stays while what it is about is
// still there and the person is still active. A cancelled one never comes back by itself.
export function choicesFor(seen: Seen, people: Person[], before?: Choices): Choices {
  const active = (id: string | null | undefined) =>
    id != null && people.some((one) => one.id === id) ? id : undefined;
  const whom = (id: string) => before?.events[id];
  return {
    people: Object.fromEntries(
      seen.appointments.map((one) => [
        one.id,
        active(before?.people[one.id]) ?? active(one.staff_id) ?? "",
      ]),
    ),
    back: Object.fromEntries(
      seen.cancelled_here.map((one) => [
        one.id,
        (one.too_long ? undefined : active(before?.back[one.id])) ?? "",
      ]),
    ),
    events: Object.fromEntries(
      seen.events.map(({ key }) => [
        key,
        whom(key) === NOBODY ? NOBODY : (active(whom(key)) ?? EVERYONE),
      ]),
    ),
  };
}

// What a new list says that the one before it did not: by id and key, what is new and what stands otherwise, and how
// many are no longer there.
export type Difference = { fresh: string[]; changed: string[]; left: number };

export const isDifferent = ({ fresh, changed, left }: Difference) =>
  fresh.length + changed.length + left > 0;

const entries = (seen: Seen) =>
  new Map<string, string>([
    ...(["appointments", "removed", "cancelled_here", "gone", "not_read"] as const).flatMap(
      (name) =>
        seen[name].map((one): [string, string] => [
          one.id,
          [name, one.starts_at, one.ends_at, one.too_long].join("|"),
        ]),
    ),
    ...seen.events.map((one: SwitchEvent): [string, string] => [
      one.key,
      [one.title, one.starts_at, one.ends_at, one.all_day, one.times].join("|"),
    ]),
  ]);

export function differenceOf(before: Seen, after: Seen): Difference {
  const [old, now] = [entries(before), entries(after)];
  const ids = [...now.keys()];
  return {
    fresh: ids.filter((id) => !old.has(id)),
    changed: ids.filter((id) => old.has(id) && old.get(id) !== now.get(id)),
    left: [...old.keys()].filter((id) => !now.has(id)).length,
  };
}

// What stops the press: how many have no person, and how many last longer than an appointment can.
export const leftToChoose = (seen: Seen, choices: Choices) => ({
  people: seen.appointments.filter((one) => !one.too_long && !choices.people[one.id]).length,
  tooLong: seen.appointments.filter((one) => one.too_long).length,
});

export function pressOf(seen: Seen, choices: Choices): SwitchPress {
  const chosen = (from: Record<string, string>) =>
    Object.entries(from).flatMap(([id, staff_id]) => (staff_id === "" ? [] : [{ id, staff_id }]));
  return {
    seen_at: seen.seen_at,
    fingerprint: seen.fingerprint,
    appointments: chosen(choices.people),
    come_back: chosen(choices.back),
    events: Object.entries(choices.events).map(([key, whom]) =>
      whom === EVERYONE || whom === NOBODY
        ? { key, block: whom }
        : { key, block: "person" as const, staff_id: whom },
    ),
  };
}

// --- back to Google ---

export type Keeps = Record<string, BackChoice["keep"]>;

// A choice is about the version the owner saw, and no other.
export const keepKey = (one: BackAppointment) => `${one.event_id}|${one.version}`;

// Cancelled here, and a whole series in Google by now: it stays there whatever is said, so nothing is asked.
export const staysAnyway = (one: BackAppointment) => !one.booked && one.google_series;

export const undecided = (conflicts: BackAppointment[], keeps: Keeps) =>
  conflicts.filter((one) => !staysAnyway(one) && keeps[keepKey(one)] === undefined);

// A booked one whose event in Google is right as it is, by the owner's word: it is there, and the API does not count it.
const keptInGoogle = (one: BackAppointment, keeps: Keeps) =>
  one.booked && keeps[keepKey(one)] === "google";

// How many of the appointments ahead Google has, the owner's word included.
export const inGoogle = (view: BackView, keeps: Keeps): Progress => ({
  copied: Math.min(
    view.total,
    view.copied + view.conflicts.filter((one) => keptInGoogle(one, keeps)).length,
  ),
  total: view.total,
});

// Every decision each time: the API stores none of them.
export const decisions = (conflicts: BackAppointment[], keeps: Keeps): BackChoice[] =>
  conflicts.flatMap((one) => {
    const keep = staysAnyway(one) ? "google" : keeps[keepKey(one)];
    return one.event_id && one.version && keep !== undefined
      ? [{ event_id: one.event_id, version: one.version, keep }]
      : [];
  });

// What the page has to show before the next press: removals and questions that the owner was not shown. By event for a
// removal, by version for a question. A view without Google showed no list, so the first one after it is not "new".
type Asked = Pick<BackView, "google" | "removals" | "conflicts">;
export const removalKeys = ({ removals }: Pick<BackView, "removals">) =>
  removals.flatMap(({ event_id }) => (event_id ? [event_id] : []));
const askedKeys = (view: Pick<BackView, "removals" | "conflicts">) => [
  ...removalKeys(view),
  ...view.conflicts.map(keepKey),
];
export const unseenIn = (shown: Asked, now: Asked) => {
  if (shown.google !== "read") return [];
  const old = new Set(askedKeys(shown));
  return askedKeys(now).filter((key) => !old.has(key));
};

export type Progress = { copied: number; total: number };
export type CopyEnd =
  | { status: "switched" }
  // Nobody looks at the page any more: the pause stays, and the copy goes on from here when it is opened again.
  | { status: "left" }
  // Not everything is in Google. `failed`: those Google did not confirm.
  | { status: "stopped"; failed: BackAppointment[]; view: BackView | null }
  | { status: "problem"; problem: SwitchProblem };

export type CopyCalls = {
  start: () => Promise<{ status: "started"; view: BackView } | SwitchProblem>;
  copy: (after: string | null) => Promise<{ status: "copied"; step: BackStep } | SwitchProblem>;
  finish: () => Promise<
    { status: "switched" } | { status: "incomplete"; view: BackView } | SwitchProblem
  >;
};

// The whole way back: the pause, batch after batch, and the change itself only when nothing was left behind. Each part
// is safe to ask for again, so "try again" and a page opened anew run the same. `shown`: what the owner pressed on. When
// something else would be removed or has to be asked by now, it stops and says so before anything is copied.
export async function copyToGoogle(
  calls: CopyCalls,
  shown: Asked,
  keeps: Keeps,
  here: () => boolean,
  onProgress: (progress: Progress) => void,
): Promise<CopyEnd> {
  const started = await calls.start();
  if (started.status !== "started") return { status: "problem", problem: started };
  if (unseenIn(shown, started.view).length > 0) {
    return { status: "stopped", failed: [], view: started.view };
  }
  const failed: BackAppointment[] = [];
  let open = undecided(started.view.conflicts, keeps).length;
  let kept = 0;
  let after: string | null = null;
  do {
    if (!here()) return { status: "left" };
    const done = await calls.copy(after);
    if (done.status !== "copied") return { status: "problem", problem: done };
    const { step } = done;
    const unsaid = undecided(step.conflicts, keeps).length;
    open += unsaid;
    kept += step.conflicts.filter((one) => keptInGoogle(one, keeps)).length;
    failed.push(...step.failed);
    onProgress({ copied: step.copied + kept, total: step.total });
    after = step.after;
  } while (after !== null);
  if (failed.length > 0 || open > 0) return { status: "stopped", failed, view: null };
  if (!here()) return { status: "left" };
  const end = await calls.finish();
  if (end.status === "switched") return end;
  if (end.status === "incomplete") return { status: "stopped", failed, view: end.view };
  return { status: "problem", problem: end };
}

export type Stayed = BackStay;
export const nothingLeft = ({ left, edited, unknown }: Stayed) =>
  left.length + edited.length + unknown.length === 0;
