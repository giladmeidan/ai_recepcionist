// What the receptionist's screen says of the settings that are SAVED (T226), by code and with no model: the profile
// (a headline, a line, labels), what is not filled in, the hints that follow from the values, and whether a save came
// after the live version. It never says "published": it describes the Brain's row, and only `savedAfterPublish`
// speaks of the live version, and only on proof.
import type { LiveVersion } from "../api/brain";
import type { BrainChange } from "../api/proposals";
import type { Configuration } from "./receptionist-configuration";
import { PREFERENCE_FIELDS, type PreferenceField } from "./receptionist-view";

export type ReplyLength = "short" | "balanced" | "detailed";
export type SavedPreferences = {
  tone?: string | null;
  reply_length?: string | null;
  greeting?: string | null;
  languages?: readonly string[] | null;
  topics_to_avoid?: string | null;
  handoff_rules?: string | null;
} | null;

// The three groups of the screen; each is a card with this id, and a link to it is `#id`.
export const GROUPS = ["speech", "greeting", "boundaries"] as const;
export type Group = (typeof GROUPS)[number];
export const groupId = (group: Group) => `receptionist-${group}`;
const GROUP_OF: Record<PreferenceField, Group> = {
  tone: "speech",
  reply_length: "speech",
  languages: "speech",
  greeting: "greeting",
  topics_to_avoid: "boundaries",
  handoff_rules: "boundaries",
};
export const groupOf = (field: PreferenceField): Group => GROUP_OF[field];

const text = (value: string | null | undefined) => (value ?? "").trim();

// Whether the owner's typed rules (T301) say when to hand over to a person: a saved configuration with handing over on
// and at least one rule that hands over. Nothing saved is the defaults, which the owner has not chosen: not "set".
export function hasTypedHandoff(configuration: Configuration | null | undefined): boolean {
  return (
    !!configuration &&
    configuration.handoff &&
    (configuration.handoff_rules ?? []).some((rule) => rule.action === "hand_off")
  );
}
const LENGTHS: readonly string[] = ["short", "balanced", "detailed"];

export type Profile = {
  // The tone as the owner wrote it; null when there is none.
  tone: string | null;
  replyLength: ReplyLength | null;
  // Hebrew is always on; English when stored; the others by their codes.
  english: boolean;
  others: string[];
  handoffSet: boolean;
  // The fields with nothing in them, in the screen's order. Languages are never among them: Hebrew is always on, so
  // the form never shows that field empty.
  missing: PreferenceField[];
  // Nothing at all is filled in.
  empty: boolean;
};

export function profileOf(saved: SavedPreferences, typedHandoff = false): Profile {
  const stored = saved?.languages ?? [];
  const filled: Record<PreferenceField, boolean> = {
    tone: text(saved?.tone) !== "",
    reply_length: LENGTHS.includes(saved?.reply_length ?? ""),
    greeting: text(saved?.greeting) !== "",
    languages: true,
    topics_to_avoid: text(saved?.topics_to_avoid) !== "",
    handoff_rules: text(saved?.handoff_rules) !== "",
  };
  const missing = PREFERENCE_FIELDS.filter((field) => !filled[field]);
  const others = stored.filter((code) => code !== "he" && code !== "en");
  const english = stored.includes("en");
  return {
    tone: filled.tone ? text(saved?.tone) : null,
    replyLength: filled.reply_length ? (saved!.reply_length as ReplyLength) : null,
    english,
    others,
    // The typed rules count as much as the words: either says when she hands over.
    handoffSet: filled.handoff_rules || typedHandoff,
    missing,
    empty: missing.length === PREFERENCE_FIELDS.length - 1 && !english && others.length === 0,
  };
}

// What the values themselves point at (at most these three; each fires on its own case only).
export type Hint = "englishGreeting" | "handoff" | "greeting";
export type HintView = { hint: Hint; group: Group };

export function hintsOf(saved: SavedPreferences, typedHandoff = false): HintView[] {
  const greeting = text(saved?.greeting);
  const hints: HintView[] = [];
  // English is on and the greeting is written, but has no Latin letter: an English customer is opened with Hebrew only.
  // (An empty greeting has its own hint below.)
  if (
    (saved?.languages ?? []).includes("en") &&
    greeting !== "" &&
    !/\p{Script=Latin}/u.test(greeting)
  ) {
    hints.push({ hint: "englishGreeting", group: "greeting" });
  }
  if (text(saved?.handoff_rules) === "" && !typedHandoff) {
    hints.push({ hint: "handoff", group: "boundaries" });
  }
  // The runtime opens a chat with its standard line when the greeting is empty (`receptionist/conversations.py`).
  if (greeting === "") hints.push({ hint: "greeting", group: "greeting" });
  return hints;
}

// A save of the preferences that came after the live version was made. `changes` holds the saves that were not undone,
// so a save that is there and later than the version is proof; a save that is not there proves nothing, and the
// answer is false (as it is with no live version or no list).
export function savedAfterPublish(
  changes: readonly BrainChange[] | null | undefined,
  live: LiveVersion | null,
): boolean {
  if (live === null || !changes) return false;
  const made = Date.parse(live.created_at);
  return changes.some(
    ({ kind, changed_at }) => kind === "preferences" && Date.parse(changed_at) > made,
  );
}
