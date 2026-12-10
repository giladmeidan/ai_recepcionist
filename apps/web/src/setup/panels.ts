import type { PanelView } from "./view";

// The answer panels' words and rules (T225, spec 5.3): pure, so every sentence form and every refusal is a unit test.
// A panel is a faster way to type: what the owner picks becomes ONE plain sentence in a fixed form, sent through the
// same path as typed text (the extraction and `said.py` read it as they read anything else). Nothing here writes
// a fact. The words come from the locale files through `Words`; the fixture `packages/eval-datasets/panel-sentences.json`
// holds every form with its exact Hebrew sentence, and the API's round-trip test reads the same file.

// A translator over the whole catalogue: `Setup.answer.week.day.0`, `Catalog.policies.deposit.panel.some.sentence`.
export type Words = (key: string, values?: Record<string, string | number>) => string;

// A sentence, or the refusal that names what is wrong: `field` is the control the focus goes to.
export type Built = { ok: true; sentence: string } | { ok: false; field: string; message: string };

const refuse = (field: string, message: string): Built => ({ ok: false, field, message });

// ---- Numbers and times -------------------------------------------------------------------------------------------

const WHOLE = /^\d{1,6}$/;
const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;
export const MAX_NAME = 60;
export const MAX_SERVICES = 6;
const PRICE = { min: 1, max: 100_000 };
const MINUTES = { min: 5, max: 600 };
const HOURS = { min: 1, max: 720 };

// A whole number inside its range, as digits without leading zeros; null when it is not.
function whole(text: string, range: { min: number; max: number }): string | null {
  const trimmed = text.trim();
  if (!WHOLE.test(trimmed)) return null;
  const n = Number(trimmed);
  return n >= range.min && n <= range.max ? String(n) : null;
}

// "09:00:00" (the API) and "09:00" (a time field) are the same time.
export function clock(text: string | null | undefined): string {
  const short = (text ?? "").trim().slice(0, 5);
  return TIME.test(short) ? short : "";
}

const squash = (text: string): string => text.replace(/\s+/g, " ").trim();

// ---- Where the words are ------------------------------------------------------------------------------------------

// The catalog's panel words of a requirement: `Catalog.policies.deposit.panel.some.sentence`.
const base = (requirement: string): string => `Catalog.${requirement}.panel`;

export const labelOf = (requirement: string, option: string, t: Words): string =>
  t(`${base(requirement)}.${option}.label`);

// ---- choice and choice_detail -------------------------------------------------------------------------------------

// A tap on an option with no field: "אין מקדמה", "אפשר להגיע בלי תור". A field's value goes in as `{value}`.
export function choiceSentence(
  requirement: string,
  option: string,
  t: Words,
  value?: { detail: "shekels" | "hours"; text: string },
): Built {
  if (value === undefined)
    return { ok: true, sentence: t(`${base(requirement)}.${option}.sentence`) };
  const number = whole(value.text, value.detail === "shekels" ? PRICE : HOURS);
  if (number === null) return refuse("detail", t("Setup.answer.number"));
  return {
    ok: true,
    sentence: t(`${base(requirement)}.${option}.sentence`, { value: number }),
  };
}

// ---- multi --------------------------------------------------------------------------------------------------------

// "אמצעי תשלום: מזומן, אשראי, ביט": the catalog's labels in the catalog's order, then the model's extras the owner
// ticked, in the order they are drawn. The list is joined here, not in the locale files.
export function multiSentence(
  requirement: string,
  order: readonly string[],
  picked: readonly string[],
  extras: readonly string[],
  t: Words,
): Built {
  const list = [
    ...order.filter((id) => picked.includes(id)).map((id) => labelOf(requirement, id, t)),
    ...extras,
  ];
  if (list.length === 0) return refuse("multi", t("Setup.answer.choose"));
  return { ok: true, sentence: t(`${base(requirement)}.sentence`, { list: list.join(", ") }) };
}

const same = (a: string, b: string): boolean =>
  squash(a).toLocaleLowerCase() === squash(b).toLocaleLowerCase();

// P6: the model's extra options that may be drawn. One equal to a catalog label (after spacing and case) is the
// catalog's own option, so it is not drawn twice; a repeated extra is drawn once. The web owns the labels (the
// server cannot read them), so this check is here.
export function drawableExtras(
  requirement: string,
  options: readonly string[],
  extras: readonly string[],
  t: Words,
): string[] {
  const labels = options.map((id) => labelOf(requirement, id, t));
  const kept: string[] = [];
  for (const extra of extras) {
    if (labels.some((label) => same(label, extra))) continue;
    if (kept.some((other) => same(other, extra))) continue;
    kept.push(extra);
  }
  return kept;
}

// ---- week ---------------------------------------------------------------------------------------------------------

export type DayInput = { state: "open" | "closed" | "unset"; opens: string; closes: string };

// The seven days, Sunday (0) first, from the server's rows: a day nobody described stays unset, never closed.
export function weekFrom(rows: PanelView["week"]): DayInput[] {
  return Array.from({ length: 7 }, (_, weekday) => {
    const row = rows?.find((one) => one.weekday === weekday);
    if (row === undefined || row.state === "unset")
      return { state: "unset", opens: "", closes: "" };
    return {
      state: row.state,
      opens: clock(row.opens_at),
      closes: clock(row.closes_at),
    };
  });
}

// "ראשון עד חמישי 09:00 עד 19:00, שישי 09:00 עד 13:00, שבת סגור": all seven days, every one chosen; consecutive days with
// the same hours (or all closed) are one part. A refusal names the day and the control to go to.
export function weekSentence(days: readonly DayInput[], t: Words): Built {
  const name = (weekday: number) => t(`Setup.answer.week.day.${weekday}`);
  for (let weekday = 0; weekday < 7; weekday++) {
    const day = days[weekday] ?? { state: "unset", opens: "", closes: "" };
    if (day.state === "unset") {
      return refuse(`week.${weekday}.state`, t("Setup.answer.week.unset", { day: name(weekday) }));
    }
    if (day.state === "closed") continue;
    // The day is chosen; what is missing is its hour.
    if (!TIME.test(day.opens)) {
      return refuse(`week.${weekday}.opens`, t("Setup.answer.week.time", { day: name(weekday) }));
    }
    if (!TIME.test(day.closes)) {
      return refuse(`week.${weekday}.closes`, t("Setup.answer.week.time", { day: name(weekday) }));
    }
    if (day.closes <= day.opens) {
      return refuse(`week.${weekday}.closes`, t("Setup.answer.week.order", { day: name(weekday) }));
    }
  }
  const key = (day: DayInput) => (day.state === "closed" ? "closed" : `${day.opens}-${day.closes}`);
  const parts: string[] = [];
  let first = 0;
  for (let weekday = 1; weekday <= 7; weekday++) {
    if (weekday < 7 && key(days[weekday]!) === key(days[first]!)) continue;
    const last = weekday - 1;
    const shown =
      first === last
        ? name(first)
        : t("Setup.answer.week.sentence.range", { first: name(first), last: name(last) });
    const day = days[first]!;
    parts.push(
      day.state === "closed"
        ? t("Setup.answer.week.sentence.closed", { days: shown })
        : t("Setup.answer.week.sentence.open", { days: shown, from: day.opens, to: day.closes }),
    );
    first = weekday;
  }
  return { ok: true, sentence: parts.join(", ") };
}

// "כמו ראשון": the day takes Sunday's choice and hours.
export const sameAsSunday = (days: readonly DayInput[]): DayInput => ({ ...days[0]! });

// ---- services -----------------------------------------------------------------------------------------------------

export type ServicesRequirement = "services.any" | "services.prices" | "services.durations";
// `named`: the name is the Brain's, shown as text and never typed.
export type ServiceInput = { name: string; price: string; minutes: string; named?: boolean };

export function servicesFrom(rows: PanelView["services"]): ServiceInput[] {
  const found = (rows ?? []).slice(0, MAX_SERVICES).map((row) => ({
    name: row.name ?? "",
    price: "",
    minutes: "",
    named: row.name !== null,
  }));
  return found.length > 0 ? found : [{ name: "", price: "", minutes: "" }];
}

// One row per line: "תספורת נשים 120 ₪, 45 דקות". A row the owner did not type in is not sent; at least one must be.
// A refusal names the row (its service, or its number when it has no name yet) and the control to go to.
export function servicesSentence(
  requirement: ServicesRequirement,
  rows: readonly ServiceInput[],
  t: Words,
): Built {
  const wantsPrice = requirement !== "services.durations";
  const wantsMinutes = requirement !== "services.prices";
  const lines: string[] = [];
  for (const [index, row] of rows.entries()) {
    const at = (control: string) => `services.${index}.${control}`;
    const price = wantsPrice ? row.price.trim() : "";
    const minutes = wantsMinutes ? row.minutes.trim() : "";
    const name = squash(row.name);
    if (price === "" && minutes === "" && (row.named === true || name === "")) continue;
    // A name the Brain holds (`named`) is shown, never typed: the limit on a typed name is not its limit.
    if (name === "" || (row.named !== true && name.length > MAX_NAME)) {
      return refuse(at("name"), t("Setup.answer.services.badName", { row: index + 1 }));
    }
    const cost = wantsPrice ? whole(price, PRICE) : null;
    // The price is asked for in every form but the lengths'. The length is asked for in the lengths' own form; in
    // "any" it is an extra, checked when it is there.
    if (wantsPrice && cost === null) {
      return refuse(at("price"), t("Setup.answer.services.badPrice", { name }));
    }
    const length = minutes === "" ? null : whole(minutes, MINUTES);
    if (wantsMinutes && length === null && (minutes !== "" || !wantsPrice)) {
      return refuse(at("minutes"), t("Setup.answer.services.badMinutes", { name }));
    }
    if (cost !== null && length !== null) {
      lines.push(t("Setup.answer.services.sentence.full", { name, price: cost, minutes: length }));
    } else if (cost !== null) {
      lines.push(t("Setup.answer.services.sentence.price", { name, price: cost }));
    } else if (length !== null) {
      lines.push(t("Setup.answer.services.sentence.minutes", { name, minutes: length }));
    }
  }
  if (lines.length === 0) {
    return refuse(
      `services.0.${wantsPrice ? "price" : "minutes"}`,
      t("Setup.answer.services.empty"),
    );
  }
  return { ok: true, sentence: lines.join("\n") };
}

// ---- The panel's state --------------------------------------------------------------------------------------------

export type AnswerState = {
  // `choice` and `choice_detail`: the option whose field is open (a detail option), or null.
  picked: string | null;
  detail: string;
  // `multi`: the catalog's ticked ids and the model's ticked extras.
  ticked: string[];
  extras: string[];
  week: DayInput[];
  services: ServiceInput[];
};

export type AnswerAction =
  | { type: "pick"; option: string }
  | { type: "detail"; value: string }
  | { type: "tick"; id: string }
  | { type: "tickExtra"; text: string }
  | { type: "day"; weekday: number; change: Partial<DayInput> }
  | { type: "sameAsSunday"; weekday: number }
  | { type: "service"; index: number; change: Partial<ServiceInput> }
  | { type: "addService" };

export function startAnswer(panel: PanelView): AnswerState {
  return {
    picked: null,
    detail: "",
    ticked: [],
    extras: [],
    week: weekFrom(panel.week),
    services: servicesFrom(panel.services),
  };
}

const toggle = (list: string[], item: string): string[] =>
  list.includes(item) ? list.filter((one) => one !== item) : [...list, item];

export function answerReduce(state: AnswerState, action: AnswerAction): AnswerState {
  switch (action.type) {
    case "pick":
      return {
        ...state,
        picked: action.option,
        detail: state.picked === action.option ? state.detail : "",
      };
    case "detail":
      return { ...state, detail: action.value };
    case "tick":
      return { ...state, ticked: toggle(state.ticked, action.id) };
    case "tickExtra":
      return { ...state, extras: toggle(state.extras, action.text) };
    case "day":
      return {
        ...state,
        week: state.week.map((day, weekday) =>
          weekday === action.weekday ? { ...day, ...action.change } : day,
        ),
      };
    case "sameAsSunday":
      return {
        ...state,
        week: state.week.map((day, weekday) =>
          weekday === action.weekday ? sameAsSunday(state.week) : day,
        ),
      };
    case "service":
      return {
        ...state,
        services: state.services.map((row, index) =>
          index === action.index ? { ...row, ...action.change } : row,
        ),
      };
    case "addService":
      return state.services.length >= MAX_SERVICES
        ? state
        : { ...state, services: [...state.services, { name: "", price: "", minutes: "" }] };
  }
}

// What the panel's "אישור" (or a tap) sends: the sentence of its kind from its state, or the refusal.
export function buildAnswer(
  requirement: string,
  panel: PanelView,
  state: AnswerState,
  t: Words,
): Built {
  switch (panel.kind) {
    case "week":
      return weekSentence(state.week, t);
    case "services":
      return servicesSentence(requirement as ServicesRequirement, state.services, t);
    case "multi": {
      const order = panel.options.map((option) => option.id);
      const extras = drawableExtras(requirement, order, panel.extra_options, t);
      return multiSentence(
        requirement,
        order,
        state.ticked,
        extras.filter((extra) => state.extras.includes(extra)),
        t,
      );
    }
    case "choice":
    case "choice_detail": {
      const option = panel.options.find((one) => one.id === state.picked);
      // Nothing picked, or a pick the panel does not have: nothing to send.
      if (option === undefined) return refuse("choice", t("Setup.answer.choose"));
      return choiceSentence(
        requirement,
        option.id,
        t,
        option.detail ? { detail: option.detail, text: state.detail } : undefined,
      );
    }
  }
}

// ---- Arrow keys ---------------------------------------------------------------------------------------------------

// Where the arrow keys move inside a row of options: up and down always go to the next and the previous; left and right
// follow the reading direction (in Hebrew the left arrow goes on). The ends wrap round; Home and End go to the ends.
// Null: not a key that moves.
export function arrowTarget(
  key: string,
  index: number,
  count: number,
  rtl: boolean,
): number | null {
  if (count < 1) return null;
  const forward = rtl ? "ArrowLeft" : "ArrowRight";
  const back = rtl ? "ArrowRight" : "ArrowLeft";
  if (key === "ArrowDown" || key === forward) return (index + 1) % count;
  if (key === "ArrowUp" || key === back) return (index - 1 + count) % count;
  if (key === "Home") return 0;
  if (key === "End") return count - 1;
  return null;
}
