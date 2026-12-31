// A suggestion's own form when its entry was changed meanwhile (T201 decision 6): the page is drawn, its form is filled
// in and sent to the real action, and drawn again with the answer, as a browser does it. What counts is what the last
// "save and approve" sends. The real browser is `tests/e2e/suggestions.spec.ts`.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { BRAIN } from "../test-support/brain";
import { catalogues, html, view } from "../test-support/businesses";
import { ME, SEEN, waiting } from "../test-support/proposals";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const approveProposal = vi.hoisted(() => vi.fn());
vi.mock("../api/proposals", () => ({ approveProposal }));
vi.mock("next/cache", () => ({ refresh: vi.fn() }));
const form = vi.hoisted(() => ({ state: { status: "idle" } as unknown }));
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useActionState: () => [form.state, "ACTION", false],
}));

import type { Waiting } from "../api/proposals";
import { approveEditedAction } from "../business/suggestion-actions";
import { SuggestionView } from "./suggestion-view";

const CHANGED = { status: "refused", reason: "changed" } as const;
const DOWN = { status: "unavailable" } as const;
type Typed = Record<string, string>;

const draw = (one: Waiting) =>
  html(
    "he",
    <SuggestionView
      details={{ business: view(), brain: BRAIN, live: null, publish: null }}
      one={one}
    />,
  );
const plain = (text: string) =>
  text
    .replaceAll("&quot;", '"')
    .replaceAll("&#x27;", "'")
    .replaceAll("&lt;", "<")
    .replaceAll("&gt;", ">")
    .replaceAll("&amp;", "&");

// What a browser sends of the form: every field, with the line breaks of the multipart encoding.
function sentBy(page: string): Typed {
  const markup = /<form.*<\/form>/s.exec(page)![0];
  const sent: Typed = {};
  for (const [tag] of markup.matchAll(/<input [^>]*>/g)) {
    sent[/ name="([^"]*)"/.exec(tag)![1]!] = plain(/ value="([^"]*)"/.exec(tag)?.[1] ?? "");
  }
  for (const [, name, text] of markup.matchAll(/<textarea[^>]* name="(\w+)"[^>]*>(.*?)<\/text/gs)) {
    sent[name!] = plain(text!);
  }
  for (const [, name, options] of markup.matchAll(/<select[^>]* name="(\w+)"[^>]*>(.*?)<\/sel/gs)) {
    const all = [...options!.matchAll(/<option value="([^"]*)"( selected="")?/g)];
    sent[name!] = (all.find((option) => option[2]) ?? all[0]!)[1]!;
  }
  return sent;
}

// Types into the page of `one` and sends it; gives back what the API was sent.
async function send(one: Waiting, typed: Typed, answer: object) {
  approveProposal.mockResolvedValueOnce(answer);
  const data = new FormData();
  for (const [name, value] of Object.entries({ ...sentBy(draw(one)), ...typed })) {
    data.set(name, value.replace(/\r?\n/g, "\r\n"));
  }
  form.state = await approveEditedAction(form.state as never, data);
  const [, , , seen, edited] = approveProposal.mock.lastCall!;
  return { seen, body: edited.body };
}

const of = (
  kind: Waiting["kind"],
  before: object | null,
  suggested: object,
  after: object | null = { ...before, ...suggested },
) => waiting({ kind, before, suggested, after });
const at = (entry: object, over: object, updated_at: string) => ({ ...entry, ...over, updated_at });

beforeEach(() => {
  vi.clearAllMocks();
  form.state = { status: "idle" };
  session.requireUser.mockResolvedValue({ claims: { sub: ME }, accessToken: "tok" });
});

describe("the entry changed while the form was open", () => {
  const place = BRAIN.location!;
  const notes = { arrival_notes: "קומה ג" };
  const contact = (over: object, seen: string) => of("location", at(place, over, seen), notes);

  it("a field nobody touched is what is written now, and what was typed stays", async () => {
    await send(contact({}, SEEN), { street: "הרצל 1" }, CHANGED);
    const now = contact({ phone: "03-2222222", email: "a@b.example", city: "בת ים" }, "later");
    const page = draw(now);
    expect(page).toContain(catalogues.he.Suggestions.changedEdited);
    expect(await send(now, {}, CHANGED)).toEqual({
      seen: "later",
      body: {
        city: "בת ים",
        street: "הרצל 1",
        phone: "03-2222222",
        email: "a@b.example",
        website: null,
        arrival_notes: "קומה ג",
      },
    });
  });

  it("every field is beside the form as it is written now, also one the suggestion says nothing of", async () => {
    await send(contact({}, SEEN), { phone: "03-9999999" }, CHANGED);
    const card = draw(contact({ phone: "03-2222222" }, "later")).split("<form")[0]!;
    expect(card).toContain("03-2222222");
  });

  it("refused twice: what was typed stays, and the rest is always the last that was written", async () => {
    await send(contact({}, SEEN), { street: "הרצל 1" }, CHANGED);
    await send(contact({ phone: "03-2" }, "second"), { website: "salon.example" }, CHANGED);
    const last = contact({ phone: "03-3", street: "ביאליק 2" }, "third");
    const { seen, body } = await send(last, {}, CHANGED);
    expect(seen).toBe("third");
    expect(body).toMatchObject({ street: "הרצל 1", website: "salon.example", phone: "03-3" });
  });

  it("another refusal before it, or after it, makes no difference", async () => {
    const first = contact({}, SEEN);
    await send(first, { street: "הרצל 1" }, DOWN);
    expect((await send(first, {}, CHANGED)).body.street).toBe("הרצל 1");
    const now = contact({ phone: "03-2" }, "later");
    await send(now, {}, DOWN);
    const { body } = await send(now, {}, CHANGED);
    expect(body).toMatchObject({ street: "הרצל 1", phone: "03-2" });
  });

  const service = BRAIN.services[0]!;
  const day = { ...BRAIN.hours[0]! };
  const preferences = BRAIN.preferences!;
  const minutes = { duration_minutes: 60 };
  const note = { weekday: 0, note: "בתיאום" };
  it.each<[string, Waiting, Typed, Waiting, object]>([
    [
      "text of several lines that nobody touched",
      of("service", at(service, { description: "א\nב" }, SEEN), minutes),
      {},
      of("service", at(service, { description: "ג\nד" }, "x"), minutes),
      { description: "ג\r\nד", duration_minutes: 60 },
    ],
    [
      "a price is its kind and its amount: the new one, when neither was touched",
      of("service", at(service, {}, SEEN), minutes),
      { description: "חדש" },
      of("service", at(service, { price_kind: "fixed", price_amount: "190.00" }, "x"), minutes),
      { description: "חדש", price_kind: "fixed", price_amount: "190" },
    ],
    [
      "... and as it was typed, when one of them was",
      of("service", at(service, {}, SEEN), minutes),
      { price_amount: "205" },
      of("service", at(service, { price_kind: "fixed", price_amount: "190.00" }, "x"), minutes),
      { price_kind: "from", price_amount: "205" },
    ],
    [
      "a day is open with its hours and break, or closed: the new one, when none was touched",
      of("hours", at(day, {}, SEEN), note),
      { note: "רק בתיאום" },
      of(
        "hours",
        at(day, { closes_at: "20:00", break_starts_at: null, break_ends_at: null }, "x"),
        note,
      ),
      { closes_at: "20:00", break_starts_at: null, break_ends_at: null, note: "רק בתיאום" },
    ],
    [
      "... and as it was typed, when one of them was",
      of("hours", at(day, {}, SEEN), note),
      { closes_at: "17:00" },
      of(
        "hours",
        at(day, { opens_at: "16:00", break_starts_at: null, break_ends_at: null }, "x"),
        note,
      ),
      { opens_at: "09:00", closes_at: "17:00", break_starts_at: "13:00", note: "בתיאום" },
    ],
    [
      "the style, which is one row",
      of("preferences", at(preferences, {}, SEEN), { greeting: "שלום!" }),
      { tone: "קצר" },
      of("preferences", at(preferences, { reply_length: "detailed", tone: "רשמי" }, "x"), {
        greeting: "שלום!",
      }),
      { greeting: "שלום!", tone: "קצר", reply_length: "detailed" },
    ],
    [
      "a language that the form does not offer",
      of("preferences", at(preferences, {}, SEEN), { languages: ["he", "ru"] }),
      {},
      of("preferences", at(preferences, { tone: "רשמי" }, "x"), { languages: ["he", "ru"] }),
      { languages: ["he", "ru"], tone: "רשמי" },
    ],
    [
      "an entry that was deleted: only what is suggested and what was typed",
      of("service", at(service, { description: "ישן" }, SEEN), { name: "תספורת", ...minutes }),
      { name: "תספורת אישה" },
      of("service", null, { name: "תספורת", ...minutes }),
      { name: "תספורת אישה", description: null, price_kind: null, duration_minutes: 60 },
    ],
    [
      "... and when that is not a whole entry any more",
      of("location", at(place, {}, SEEN), notes),
      { phone: "03-2" },
      of("location", null, notes, null),
      { city: "", street: null, phone: "03-2", arrival_notes: "קומה ג" },
    ],
    [
      "an entry that appeared: its other fields are in the form now",
      of("service", null, { name: "תספורת", ...minutes }),
      { price_kind: "fixed", price_amount: "90" },
      of("service", at(service, { description: "חדש" }, "x"), { name: "תספורת", ...minutes }),
      { description: "חדש", price_kind: "fixed", price_amount: "90", duration_minutes: 60 },
    ],
  ])("%s", async (_, shown, typed, now, expected) => {
    await send(shown, typed, CHANGED);
    expect((await send(now, {}, CHANGED)).body).toMatchObject(expected);
  });
});
