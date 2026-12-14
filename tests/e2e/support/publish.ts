import { execFileSync } from "node:child_process";
import path from "node:path";
import type { Page } from "@playwright/test";
import { callApi } from "./api";

// Publishing in the specs (T307), now that it has gates and takes the hash of the draft. What a spec needs published
// and does not test goes through the API as the signed-in person, as the screen does: `completeCriticalFacts` fills
// in only what is missing of the critical requirements (the Brain's `salon-template.json`), and `publishDraft` reads
// the view and publishes the hash it shows. A spec that tests the screen clicks it instead.

type Entry = Record<string, unknown>;
type Brain = {
  location: Entry | null;
  hours: Entry[];
  policies: { topic: string; statement: string }[];
  preferences: Entry | null;
};

const CRITICAL_POLICIES = ["cancellation", "late_arrival", "no_show", "deposit", "payment_methods"];
const HOURS_FIELDS = [
  "is_closed",
  "opens_at",
  "closes_at",
  "break_starts_at",
  "break_ends_at",
  "note",
];
const clock = (value: unknown) => (typeof value === "string" ? value.slice(0, 5) : null);

// Adds what the gates need besides a service with a price: a city and a phone, the seven weekdays (a day nobody
// said anything about is closed), a policy of each critical topic, and the owner's words about handing over. The
// handoff gate reads T301's typed rules first (their defaults hand over for a person asked for and a complaint); the
// words are its other "when", so they also cover a configuration saved with no rule. Whatever is there stays.
export async function completeCriticalFacts(page: Page, businessId: string): Promise<void> {
  const base = `/v1/businesses/${businessId}/brain`;
  const brain = await callApi<Brain>(page, "GET", base);

  const location = brain.location;
  if (!location?.phone) {
    await callApi(page, "PUT", `${base}/location`, {
      city: location?.city ?? "תל אביב",
      street: location?.street ?? null,
      phone: "03-555-0100",
      email: location?.email ?? null,
      website: location?.website ?? null,
      arrival_notes: location?.arrival_notes ?? null,
    });
  }

  const weekly = brain.hours.filter((day) => day.weekday != null);
  if (weekly.length < 7) {
    const days = [0, 1, 2, 3, 4, 5, 6].map((weekday) => {
      const known = weekly.find((day) => day.weekday === weekday);
      if (!known) return { weekday, is_closed: true };
      const day: Entry = { weekday };
      for (const name of HOURS_FIELDS) {
        day[name] = name.endsWith("_at") ? clock(known[name]) : (known[name] ?? null);
      }
      return day;
    });
    await callApi(page, "PUT", `${base}/weekly-hours`, { days });
  }

  const missing = CRITICAL_POLICIES.filter(
    (topic) => !brain.policies.some((p) => p.topic === topic),
  );
  if (missing.length > 0) {
    const policies = [
      ...brain.policies.map(({ topic, statement }) => ({ topic, statement })),
      ...missing.map((topic) => ({ topic, statement: `מדיניות ${topic}` })),
    ];
    await callApi(page, "PUT", `${base}/policies`, { policies });
  }

  const preferences = brain.preferences;
  if (!preferences?.handoff_rules) {
    await callApi(page, "PUT", `${base}/preferences`, {
      greeting: preferences?.greeting ?? null,
      tone: preferences?.tone ?? null,
      reply_length: preferences?.reply_length ?? null,
      topics_to_avoid: preferences?.topics_to_avoid ?? null,
      languages: preferences?.languages ?? ["he"],
      handoff_rules: "מעבירים לבעלת העסק",
    });
  }
}

// A finished, passing simulation of the draft as it is now (T306 D7): the publish gate "mandatory scenarios" asks for
// one on the very draft that is published, so a spec calls this after its last edit and before it publishes, by this
// helper or by clicking the screen's button. `simulate_draft.py` stores the draft and writes the run and its results
// the way the integration tests do; the screen and the real worker's run are tested on their own.
export function simulateDraft(businessId: string): void {
  if (!/^[0-9a-f-]{36}$/.test(businessId)) throw new Error("not a business id");
  const command = ["run", "--locked", "--all-packages", "python"];
  execFileSync("uv", [...command, "tests/e2e/support/simulate_draft.py", businessId], {
    cwd: path.resolve(__dirname, "../../.."),
    encoding: "utf8",
    timeout: 60_000,
  });
}

// What the owner does on the screen, without it: a simulation of the draft, the draft's hash from the view, then the
// publish with that hash.
export async function publishDraft(page: Page, businessId: string): Promise<void> {
  simulateDraft(businessId);
  const base = `/v1/businesses/${businessId}/snapshots`;
  const view = await callApi<{ draft_hash: string }>(page, "GET", `${base}/publish`);
  await callApi(page, "POST", base, { approved_hash: view.draft_hash });
}

// The typed rules as they are before the owner chooses (T301 Q4): handing over on, a person asked for and a complaint
// hand over. `setHandoff(page, id, false)` switches handing over off, which the handoff gate does not accept.
export async function setHandoff(page: Page, businessId: string, on: boolean): Promise<void> {
  await callApi(page, "PUT", `/v1/businesses/${businessId}/brain/configuration`, {
    take_message: true,
    handoff: on,
    capture_lead: false,
    book: false,
    upselling: false,
    outside_hours: "as_usual",
    handoff_rules: [
      { condition: "asks_for_person", action: "hand_off" },
      { condition: "complaint", action: "hand_off" },
    ],
  });
}
