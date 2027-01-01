import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html } from "../test-support/businesses";
import { FACT_FIELDS } from "../chat/facts";
import type { Chat, Pending } from "../chat/state";
import type { TurnView } from "../chat/sse";
import { Transcript } from "./playground-parts";

const CHAT = {
  id: "33333333-3333-4333-8333-333333333333",
  version: 2,
  greeting: "שלום, כאן מספרת דנה",
};
const ENTRY_ID = "22222222-2222-4222-8222-222222222221";
const noop = vi.fn();

const turn = (over: Partial<TurnView> = {}): TurnView => ({
  turn: 1,
  customer_text: "כמה עולה תספורת?",
  state: "replied",
  reply: {
    outcome: "answered",
    parts: [{ type: "text", text: "תספורת אישה עולה 120 שקלים." }],
    facts: [{ key: "services/1", section: "services", id: ENTRY_ID }],
    dropped_facts: 0,
    held_back: 0,
  },
  actions: [],
  facts_used: [
    {
      key: "services/1",
      section: "services",
      id: ENTRY_ID,
      fields: {
        name: "תספורת אישה",
        description: null,
        price: "fixed 120.00 ILS",
        duration_minutes: 45,
        secret_internal: "NOT-FOR-THE-PAGE",
      },
    },
  ],
  ...over,
});

const draw = (
  locale: "he" | "en",
  turns: TurnView[],
  over: { pending?: Pending | null; idle?: boolean; live?: boolean; chat?: Chat } = {},
) =>
  html(
    locale,
    <Transcript
      chat={over.chat ?? CHAT}
      barId="bar"
      live={over.live ?? true}
      turns={turns}
      pending={over.pending ?? null}
      idle={over.idle ?? true}
      onChoose={noop}
      onTryAgain={noop}
    />,
  );

describe.each(["he", "en"] as const)("the transcript in %s", (locale) => {
  const m = catalogues[locale].Playground;

  it("starts with the greeting, says which version the chat is on, and lists the turns in order", () => {
    const out = draw(locale, [turn(), turn({ turn: 2, customer_text: "תודה" })]);
    expect(out).toContain(esc(CHAT.greeting));
    expect(out).toContain(m.chatOnLive.replace("{version}", "2"));
    expect(out.indexOf("כמה עולה")).toBeLessThan(out.indexOf("תודה"));
    expect(out).toContain(`aria-label="${m.transcript}"`);
  });

  it("says whether the chat's version is the live one, in words, so a chat on an old version is never mistaken for a live one", () => {
    expect(draw(locale, [], { live: true })).toContain(m.chatOnLive.replace("{version}", "2"));
    expect(draw(locale, [], { live: true })).not.toContain('data-slot="badge"');
    const old = draw(locale, [], { live: false });
    expect(old).toContain(m.chatOnOld.replace("{version}", "2"));
    expect(old).not.toContain(m.chatOnLive.replace("{version}", "2"));
  });

  // T368: a draft chat has no version. It is marked, says that a change needs a new chat, and is never "live",
  // also when nothing is live (both sides of that comparison are then absent).
  it("marks a draft chat, says a change needs a new chat, and never calls it live", () => {
    for (const live of [false, true]) {
      const out = draw(locale, [], { live, chat: { ...CHAT, version: null } });
      expect(out).toContain(esc(m.chatOnDraft));
      expect(out).toContain(esc(m.chatOnDraftHelp));
      // Told apart from a live chat at a glance, not only by its words.
      expect(out).toMatch(new RegExp(`data-slot="badge"[^>]*>${m.versionDraft}</span>`));
      expect(out).not.toContain(m.chatOnLive.split("{version}")[0]);
      expect(out).not.toContain(m.chatOnOld.replace("{version}", ""));
    }
  });

  it("says that the draft is the same as the version the chat opened on", () => {
    const out = draw(locale, [], { chat: { ...CHAT, sameAsDraft: true } });
    expect(out).toContain(esc(m.draftSame.replace("{version}", "2")));
    expect(out).toContain(m.chatOnLive.replace("{version}", "2"));
    expect(draw(locale, [])).not.toContain(esc(m.draftSame.replace("{version}", "2")));
  });

  it("renders what the customer and the model wrote as text, never as markup, with dir=auto", () => {
    const evil = '<img src=x onerror="alert(1)"> **bold** [link](http://evil.example)';
    const out = draw(locale, [
      turn({
        customer_text: evil,
        reply: {
          outcome: "answered",
          parts: [{ type: "text", text: `<script>alert(2)</script> ${evil}` }],
          facts: [],
          dropped_facts: 0,
          held_back: 0,
        },
        facts_used: [],
      }),
    ]);
    expect(out).not.toMatch(/<img|<script|<a href="http:\/\/evil/);
    expect(out).toContain(esc(evil));
    expect(out).toContain('dir="auto"');
    expect(out).not.toContain("dangerouslySetInnerHTML");
  });

  it("shows the facts used in words: the section and the fields, with the price as money and no key or id", () => {
    const out = draw(locale, [turn()]);
    expect(out).toContain(m.facts.summary.replace("{count}", "1"));
    expect(out).toContain(m.facts.sections.services);
    expect(out).toContain(m.facts.fields.name);
    expect(out).toContain(m.facts.fields.price);
    expect(out).toContain("תספורת אישה");
    expect(out).toMatch(/120/);
    expect(out).toContain("₪");
    expect(out).toContain(m.facts.minutes.replace("{minutes}", "45"));
    for (const raw of [
      "services/1",
      ENTRY_ID,
      "duration_minutes",
      "NOT-FOR-THE-PAGE",
      "secret_internal",
      "fixed 120",
    ]) {
      expect(out, raw).not.toContain(raw);
    }
  });

  it("keeps a long list of facts usable: few are open entries, many are one folded line each", () => {
    const entry = (n: number) => ({
      key: `services/${n}`,
      section: "services",
      id: ENTRY_ID,
      fields: { name: `שירות ${n}`, price: "fixed 100.00 ILS" },
    });
    const many = turn({ facts_used: Array.from({ length: 40 }, (_, n) => entry(n + 1)) });
    const out = draw(locale, [many]);
    expect(out).toContain(m.facts.summary.replace("{count}", "40"));
    // The whole list, and each entry in its own folded <details>, with its first value on the line.
    expect(out.match(/<details/g)).toHaveLength(41);
    expect(out).toContain("שירות 40");
    // The page scrolls, not the list: no scroll box inside the page.
    expect(out).not.toContain("max-h-96");
    expect(out).not.toContain("overflow-y-auto");
    const few = draw(locale, [
      turn({ facts_used: Array.from({ length: 3 }, (_, n) => entry(n + 1)) }),
    ]);
    expect(few.match(/<details/g)).toHaveLength(1);
  });

  it("shows a special day's date for the reader's language, never as 2026-12-25", () => {
    const holiday = turn({
      facts_used: [
        {
          key: "hours/9",
          section: "hours",
          id: ENTRY_ID,
          fields: { date: "2026-12-25", closed: true },
        },
      ],
    });
    const out = draw(locale, [holiday]);
    expect(out).not.toContain("2026-12-25");
    expect(out).toContain(locale === "he" ? "25 בדצמ׳ 2026" : "Dec 25, 2026");
  });

  it("has a word for every field a fact can show", () => {
    for (const field of FACT_FIELDS) expect(m.facts.fields[field], field).toBeTruthy();
  });

  it("shows no facts block for a reply that used none", () => {
    expect(draw(locale, [turn({ facts_used: [] })])).not.toContain("<details");
  });

  it("says when the receptionist did not know", () => {
    const unknown = turn({
      reply: {
        outcome: "unknown",
        parts: [{ type: "text", text: "אין לי את הפרט הזה." }],
        facts: [],
        dropped_facts: 0,
        held_back: 0,
      },
      facts_used: [],
    });
    expect(draw(locale, [unknown])).toContain(m.outcomeUnknown);
    expect(draw(locale, [turn()])).not.toContain(m.outcomeUnknown);
  });

  it("shows an action line with its words and folded technical details, for each action", () => {
    const out = draw(locale, [
      turn({
        actions: [
          {
            tool: "take_message",
            version: 1,
            result: "message_taken",
            result_id: ENTRY_ID,
            repeat: false,
          },
          {
            tool: "handoff_to_human",
            version: 1,
            result: "handed_off",
            result_id: ENTRY_ID,
            repeat: true,
          },
          {
            tool: "create_booking",
            version: 1,
            result: "booked",
            result_id: ENTRY_ID,
            repeat: false,
          },
          {
            tool: "capture_lead",
            version: 1,
            result: "lead_captured",
            result_id: ENTRY_ID,
            repeat: false,
          },
          {
            tool: "from_the_future",
            version: 3,
            result: "something_new",
            result_id: ENTRY_ID,
            repeat: false,
          },
        ],
      }),
    ]);
    expect(out).toContain(m.actions.message_taken);
    expect(out).toContain(m.actions.handed_off);
    expect(out).toContain(m.actions.booked);
    expect(out).toContain(m.actions.lead_captured);
    expect(out).toContain(m.actions.repeat);
    expect(out).toContain(m.actions.other);
    expect(out.match(new RegExp(m.actions.technical, "g"))).toHaveLength(5);
    expect(out).toContain("take_message.v1 → message_taken");
    expect(out).toContain("create_booking.v1 → booked");
    // A small status pill for the four actions it knows, none for the unknown one.
    expect(out).toContain(`>${m.actions.status.message_taken}</span>`);
    expect(out).toContain(`>${m.actions.status.handed_off}</span>`);
    expect(out).toContain(`>${m.actions.status.booked}</span>`);
    expect(out).toContain(`>${m.actions.status.lead_captured}</span>`);
    expect(out.match(/inline-flex h-5\.5/g)).toHaveLength(4);
    // The line before the reply, the technical part in its own left-to-right block.
    expect(out.indexOf(m.actions.message_taken)).toBeLessThan(out.indexOf("תספורת אישה עולה"));
    expect(out).toContain('dir="ltr"');
    expect(out).not.toContain(ENTRY_ID);
  });

  it("offers the choices on the last reply only, and never while something runs", () => {
    const withChoices = (n: number) =>
      turn({
        turn: n,
        reply: {
          outcome: "clarify",
          parts: [
            { type: "text", text: "איזה שירות?" },
            {
              type: "choices",
              options: [
                { id: "c1", label: "תספורת" },
                { id: "c2", label: "צבע" },
              ],
            },
          ],
          facts: [],
          dropped_facts: 0,
          held_back: 0,
        },
        facts_used: [],
      });
    const out = draw(locale, [withChoices(1), withChoices(2)]);
    expect(out.match(/<button\b/g)).toHaveLength(2);
    expect(out).toContain(`aria-label="${m.choices}"`);
    expect(draw(locale, [withChoices(1)], { idle: false })).not.toContain("<button");
  });

  it.each([
    ["model_overloaded", "busy"],
    ["budget_exhausted", "budget"],
    ["unconfirmed_action", "unconfirmedAction"],
  ] as const)(
    "shows a failed turn (%s) in plain words and offers a retry on the last turn",
    (code, words) => {
      const failed = turn({ state: "failed", reply: null, failure_code: code, facts_used: [] });
      const out = draw(locale, [failed]);
      expect(out).toContain(esc(m.failure[words]));
      expect(out).toContain(esc(failed.customer_text));
      expect(out).toContain(m.tryAgain);
      expect(out).not.toContain(code);
      expect(draw(locale, [failed, turn({ turn: 2 })])).not.toContain(m.tryAgain);
      expect(draw(locale, [failed], { idle: false })).not.toContain(m.tryAgain);
    },
  );

  it("shows a turn that is running as waiting, and the send on its way with the text so far", () => {
    const running = turn({ state: "running", reply: null, facts_used: [] });
    expect(draw(locale, [running])).toContain(m.waiting);
    const pending: Pending = {
      key: "k",
      text: "שאלה חדשה",
      partial: "אני בודק",
      actions: [],
      before: 0,
    };
    const out = draw(locale, [], { pending });
    expect(out).toContain("שאלה חדשה");
    expect(out).toContain("אני בודק");
    expect(out).toContain('aria-busy="true"');
    expect(draw(locale, [], { pending: { ...pending, partial: "" } })).toContain(m.writing);
    // The stored running turn stands in for the send waiting on it: the text is not drawn twice, and the text
    // shown so far stays, not "waiting".
    const both = draw(locale, [running], { pending });
    expect(both.match(/אני בודק/g)).toHaveLength(1);
    expect(both).not.toContain(m.waiting);
  });

  it("gives every bubble its speaker: the customer's for a screen reader, the receptionist's in sight", () => {
    const out = draw(locale, [turn()]);
    expect(out).toContain(`<span class="sr-only">${m.customer}: </span>`);
    // The one chat look (T219): her name above her bubble, in cobalt, as on the setup screen.
    expect(out).toContain(
      `<span class="text-caption font-medium text-brand">${m.receptionist}</span>`,
    );
  });

  it("makes what is tapped on a phone big enough: the technical summary, the facts, the choices", () => {
    const withChoices = turn({
      actions: [
        {
          tool: "take_message",
          version: 1,
          result: "message_taken",
          result_id: ENTRY_ID,
          repeat: false,
        },
      ],
      reply: {
        outcome: "clarify",
        parts: [{ type: "choices", options: [{ id: "c1", label: "תספורת" }] }],
        facts: [],
        dropped_facts: 0,
        held_back: 0,
      },
    });
    const out = draw(locale, [withChoices]);
    expect(out).toMatch(/<summary class="min-h-11 cursor-pointer py-3\.5">/);
    expect(out).toMatch(/<summary class="min-h-11 cursor-pointer py-3">/);
    expect(out).toContain("min-h-11");
  });
});

describe("numbers inside a Hebrew line", () => {
  const said = (text: string) =>
    draw("he", [
      turn({
        customer_text: "שאלה",
        reply: {
          outcome: "answered",
          parts: [{ type: "text", text }],
          facts: [],
          dropped_facts: 0,
          held_back: 0,
        },
      }),
    ]);
  const run = (text: string) => `<bdi dir="ltr" class="whitespace-nowrap">${text}</bdi>`;

  it("keeps a phone number, a time range and a date together, left to right", () => {
    const page = said("פתוח 09:00-18:00, ב-10.12, טלפון 03-000-0000 או +972520000000.");
    for (const number of ["09:00-18:00", "10.12", "03-000-0000", "+972520000000"]) {
      expect(page).toContain(run(number));
    }
  });

  it("leaves plain numbers and prices in the line, and lets a long row of digits wrap", () => {
    const page = said(`תספורת עולה ₪120 ונמשכת 60 דקות ${"1".repeat(60)}`);
    expect(page).toContain(`תספורת עולה ₪120 ונמשכת 60 דקות ${"1".repeat(60)}`);
  });
});
