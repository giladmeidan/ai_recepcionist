// What a person typed in the create form, carried across the language switch (T075, D7-D11).
//
// This module lives in browser memory and nowhere else. It is also loaded on the SERVER (the form
// is server-rendered), and server memory is shared by every user: only event handlers and effects
// may write to `reader` and `draft`, because those never run on the server. A write during render
// would show one owner's business name to another. Render may only read (`peekDraft`).
//
// The flow: the mounted create form registers a reader. The language link calls `keepDraft()` when
// Next starts a client-side navigation, which stores what the reader returns. The form in the other
// language reads it while rendering (it cannot clear it then: React may render twice before it
// commits) and its effect registers itself, which clears it. The draft is also cleared when the
// form that stored it unmounts, so it never waits for the next person if the navigation ends
// somewhere else (an expired session redirects to sign-in).
import type { CreateBusinessState } from "./actions";
import { isCategory } from "./rules";

export type Draft = { name: string; timeZone: string; category: string };

export const START: CreateBusinessState = {
  name: "",
  timeZone: "",
  category: "",
  errors: { name: null, timeZone: null, category: null, form: null },
};

let reader: (() => Draft | null) | null = null;
let draft: Draft | null = null;

// For an effect. Clears any draft (the form that wanted it has already rendered with it) and
// returns the cleanup, which removes the reader only if it is still this one: an old form's late
// cleanup must not remove the new form's reader or its draft.
export function registerDraftReader(read: () => Draft | null): () => void {
  reader = read;
  draft = null;
  return () => {
    if (reader !== read) return;
    reader = null;
    draft = null;
  };
}

// For the language link's `onNavigate`. With no form registered it does nothing.
export function keepDraft(): void {
  if (reader) draft = reader();
}

// For render: reads, never clears.
export function peekDraft(): Draft | null {
  return draft;
}

// No `name` entry means the form is being sent (its fields are disabled): keep nothing, a refilled
// form would invite a duplicate.
export function draftFromForm(data: FormData): Draft | null {
  const name = data.get("name");
  if (typeof name !== "string") return null;
  const zone = data.get("time_zone");
  const category = data.get("category");
  return {
    name,
    timeZone: typeof zone === "string" ? zone : "",
    category: typeof category === "string" ? category : "",
  };
}

// The form's first state. A zone or category that is not one of the form's own options is dropped
// (the field's normal start); the server action checks everything again.
export function startState(found: Draft | null, timeZones: readonly string[]): CreateBusinessState {
  if (!found) return START;
  return {
    ...START,
    name: found.name,
    timeZone: timeZones.includes(found.timeZone) ? found.timeZone : "",
    category: isCategory(found.category) ? found.category : "",
  };
}
