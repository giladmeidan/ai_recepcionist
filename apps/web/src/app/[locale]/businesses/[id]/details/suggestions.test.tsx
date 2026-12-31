// What was suggested, on the first page of the Business Brain and on a page of its own (T201 criteria 14, 16, 17).
// Choosing, the focus and the keyboard need a browser: tests/e2e/suggestions.spec.ts.
import { createTranslator } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { BRAIN } from "../../../../../test-support/brain";
import { catalogues, esc, html, ID, OTHER_ID, view } from "../../../../../test-support/businesses";
import {
  change,
  ME,
  origin,
  proposalId,
  proposals,
  replaced,
  SEEN,
  waiting,
} from "../../../../../test-support/proposals";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  getBusiness: vi.fn(),
  readBrain: vi.fn(),
  readLiveVersion: vi.fn(),
  readProposals: vi.fn(),
}));
const snapshotsApi = vi.hoisted(() => ({ readPublishView: vi.fn() }));
vi.mock("../../../../../api/snapshots", () => snapshotsApi);
vi.mock("../../../../../api/businesses", () => api);
vi.mock("../../../../../api/brain", () => api);
vi.mock("../../../../../api/proposals", () => api);
const decideAction = vi.hoisted(() => vi.fn());
const approveEditedAction = vi.hoisted(() => vi.fn());
vi.mock("../../../../../business/suggestion-actions", () => ({
  decideAction,
  approveEditedAction,
}));
// The state of the suggestions' own forms only.
const form = vi.hoisted(() => ({ state: { status: "idle" } as unknown }));
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useActionState: (action: unknown) => [
    action === decideAction || action === approveEditedAction ? form.state : { status: "idle" },
    "ACTION",
    false,
  ],
}));
vi.mock("../../../../../business/undo-action", () => ({ undoAction: vi.fn() }));
vi.mock("../../../../../business/details-actions", () => ({
  saveDetailsAction: vi.fn(),
  deleteEntryAction: vi.fn(),
}));
const jar = vi.hoisted(() => ({ approved: false }));
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: () => (jar.approved ? { value: "1" } : undefined) }),
}));
vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale }: { locale: "he" | "en" }) =>
    createTranslator({ locale, messages: catalogues[locale], namespace: "Suggestions" }),
}));

import DetailsPage from "./page";
import SuggestionPage, { generateMetadata } from "./suggestions/[proposal]/page";

const he = catalogues.he.Suggestions;
const path = `/businesses/${ID}/details`;
const ONE = proposalId(1);

const shows = (over: object | null, role = "owner") => {
  api.getBusiness.mockResolvedValue({ status: "ok", business: view({ role }) });
  api.readBrain.mockResolvedValue({ status: "ok", brain: BRAIN });
  api.readLiveVersion.mockResolvedValue({ status: "ok", live: null });
  snapshotsApi.readPublishView.mockResolvedValue({ status: "error" });
  api.readProposals.mockResolvedValue(
    over === null ? { status: "error" } : { status: "ok", proposals: proposals(over) },
  );
};
const text = (out: string) => out.replace(/<[^>]*>/g, "|").replace(/\|+/g, "|");
// The suggestions' part of the first page, its default tab.
const draw = async (locale: "he" | "en" = "he") => {
  const page = { params: Promise.resolve({ locale, id: ID }), searchParams: Promise.resolve({}) };
  const out = html(locale, await DetailsPage(page));
  expect(out).toMatch(/<a data-slot="tab" aria-current="page" [^>]*href="[^"]*\/details"/);
  return /<section aria-labelledby=.*?<\/section>/s.exec(out)?.[0] ?? "";
};
const list = async (ones: object[], role?: string) => {
  shows({ waiting: ones }, role);
  return draw();
};
// The groups that fold, and the cards of those that differ.
const cards = (out: string) => out.split(/(?=<details(?: open="")? class="group\/group)/).slice(1);
const isOpen = (card: string) => card.startsWith('<details open=""');
const conflicts = (out: string) => out.split('<div data-slot="card"').slice(1);
// The radios of a card, by the text of the label around each.
const radios = (card: string) =>
  [...card.matchAll(/<label data-slot="radio".*?<\/label>/gs)].map((found) => text(found[0]));
const names = (out: string, tag: string) =>
  [...out.matchAll(new RegExp(`<${tag} [^>]*aria-label="([^"]*)"`, "g"))].map((found) => found[1]);
const differing = [
  waiting({ blocks: ["suggestions_differ"], disagrees_with: [proposalId(3)] }),
  waiting({ id: proposalId(3), blocks: ["suggestions_differ"], disagrees_with: [ONE] }),
];

beforeEach(() => {
  vi.clearAllMocks();
  jar.approved = false;
  form.state = { status: "idle" };
  session.requireUser.mockResolvedValue({ claims: { sub: ME }, accessToken: "tok" });
});

describe("the suggestions that wait", () => {
  it("are grouped, the critical ones first and marked, each with its count; only the first is open", async () => {
    const faq = { question: "חניה?", answer: "כן" };
    const policy = { topic: "pets", statement: "אפשר" };
    const out = cards(
      await list([
        waiting({ id: proposalId(4), kind: "faq", after: faq, suggested: faq }),
        waiting({ id: proposalId(5), kind: "policy", after: policy, suggested: policy }),
        waiting(),
        replaced(),
      ]),
    );
    expect(out.map((card) => text(card.slice(card.indexOf("<h3"), card.indexOf("<ul"))))).toEqual([
      "|מחירים|חשוב במיוחד|הצעה אחת|",
      "|מדיניות|חשוב במיוחד|הצעה אחת|",
      "|כל השאר|הצעה אחת|",
    ]);
    expect(out.map(isOpen)).toEqual([true, false, false]);
    // Only what may go in bulk can be chosen, one by one or all at once above the list. The bar at the bottom of the
    // screen comes only once something is chosen (T213 R2).
    expect(names(out[0]!, "input")).toEqual(["בחירה: קיצוץ קצוות"]);
    const all = await draw();
    expect(text(/<label data-slot="checkbox".*?<\/label>/s.exec(all)![0])).toBe(
      "|בחירת כל מה שאפשר לאשר יחד (3)|",
    );
    expect(all.indexOf('data-slot="checkbox"')).toBeLessThan(all.indexOf("<details"));
    expect(all).not.toContain("sticky");
  });

  it("a group in which nothing may go together has nothing to choose", async () => {
    expect(await list([replaced()])).not.toContain('type="checkbox"');
  });

  it("a new one: its value, source, place, date, quote, confidence and status", async () => {
    const out = await list([waiting()]);
    for (const part of [
      "|קיצוץ קצוות|",
      "70",
      "20 דקות",
      "האתר",
      "|salon.example|",
      "|salon.example/prices|",
      "נקרא ב־4 בדצמבר 2026",
      "|קיצוץ קצוות – 70 ₪|",
      `|${he.confidence.high}|`,
      `|${he.status.suggested}|`,
    ]) {
      expect(text(out)).toContain(part);
    }
    expect(text(out)).not.toContain(he.before);
  });

  it("one from a file: the file, its page as 'עמ׳ N', the quote; a rule with no topic says so (T206)", async () => {
    const file = {
      source: "file",
      source_name: "מחירון.pdf",
      source_place: "2",
      quote: "ביטול עד 24 שעות מראש",
      source_date_kind: "read",
    };
    const plainOne = text(await list([waiting(file)]));
    expect(plainOne).toContain("קובץ · |מחירון.pdf|");
    expect(plainOne).toContain("|עמ׳ 2|");
    expect(plainOne).toContain("|ביטול עד 24 שעות מראש|");
    expect(plainOne).not.toContain(he.notes.policy_without_topic);
    const noTopic = text(await list([waiting({ ...file, note: "policy_without_topic" })]));
    expect(noTopic).toContain(he.notes.policy_without_topic);
    // A website's place is its address, not a page.
    expect(text(await list([waiting({ source_place: "2" })]))).not.toContain("עמ׳");
  });

  // T209 criterion 5: a lone suggestion that replaces a known value is a card, with the Brain's value as an option.
  it("one that replaces a price is a card: its value and the Brain's, none chosen, and the button waits for a choice", async () => {
    const out = await list([replaced({ confidence: "check" })]);
    expect(conflicts(out)).toHaveLength(1);
    const card = conflicts(out)[0]!;
    expect(text(card)).toContain(`|${he.status.conflict}|`);
    expect(text(card)).toContain(catalogues.he.Conflicts.hintBrain);
    // The Brain's value is first: what is written now, then what is suggested.
    const [brain, suggested] = radios(card);
    expect(suggested).toContain("200");
    expect(brain).toContain(catalogues.he.Conflicts.brainNow);
    expect(brain).toContain("180.50");
    expect(card).not.toMatch(/checked=""/);
    expect(card).toMatch(
      new RegExp(`<button[^>]*disabled=""[^>]*>.*?${catalogues.he.Conflicts.approveChosen}`, "s"),
    );
    expect(text(card)).toContain(`|${he.confidence.check}|`);
    // Where the Brain's value came from: its own source, or the owner.
    expect(text(card)).toContain("הוזן על ידך ב־4 בדצמבר 2026");
    expect(card).toContain(`href="${path}/suggestions/${replaced().id}"`);
    // It is a card and not also a line.
    expect(out).not.toContain('class="group/group');
  });

  it("the Brain's value says where it came from when a suggestion was approved", async () => {
    const before = replaced().before as { id: string };
    shows({
      waiting: [replaced()],
      origins: [
        origin({ entry_id: before.id, quote: "תספורת – 180.50 ₪", source_date_kind: "document" }),
      ],
    });
    const out = text(await draw());
    expect(out).toContain("|salon.example|");
    expect(out).toContain("|תספורת – 180.50 ₪|");
    expect(out).toContain("תאריך המסמך: דצמבר 2026");
    expect(out).not.toContain("הוזן על ידך");
  });

  it("an approval alone, with no set, still says what it was shown", async () => {
    expect(await list([waiting()])).toContain('<input type="hidden" name="seen" value="none"/>');
  });

  it("of a list of fields only those that change are there", async () => {
    const before = { ...BRAIN.location, updated_at: SEEN };
    const suggested = { phone: "03-1112222", email: "a@b.example" };
    const out = text(
      await list([
        waiting({
          kind: "location",
          before,
          after: { ...before, ...suggested },
          blocks: ["replaces_value"],
          suggested,
        }),
      ]),
    );
    for (const part of ["03-5550000", "03-1112222", "a@b.example"]) expect(out).toContain(part);
    expect(out).not.toContain("סוקולוב");
  });

  it("what the Brain already says is said so, and not shown as a change; who cannot approve reads only that", async () => {
    const known = replaced({ after: replaced().before, blocks: [] });
    const out = text(await list([known]));
    expect(out).toContain(`|${he.same}|`);
    expect(out).not.toContain(he.after);
    expect(text(await list([known], "viewer"))).toContain(`|${he.sameReadOnly}|`);
  });

  it("the style: every language by its name, also one that the form does not have", async () => {
    const before = { ...BRAIN.preferences, languages: ["he"], updated_at: SEEN };
    const suggested = { languages: ["he", "ru"] };
    const after = { ...before, ...suggested };
    const one = waiting({ kind: "preferences", before, after, suggested });
    expect(text(await list([one]))).toMatch(/\|שפות\|עברית\|.*\|שפות\|עברית ורוסית\|/);
    shows({ waiting: [one] });
    expect(text(await draw("en"))).toContain("|Hebrew and Russian|");
  });

  it("how many wait is in the heading, for who does not see the tab", async () => {
    shows({ waiting: [waiting(), replaced()], changes: [change()] });
    const out = await draw();
    expect(out).toMatch(/<h2 id="[^"]*" class="sr-only">/);
    expect(text(out)).toContain(`|${he.title} · שתי הצעות|`);
  });

  it("each folds to a line: its name, what it would make after what it says now, its source and status", async () => {
    const line = /<summary.*?<\/summary>/s.exec(
      cards(await list([replaced({ blocks: [] })]))[0]!.split("<ul>")[1]!,
    )![0];
    expect(text(line)).toMatch(
      /\|תספורת\|.*180\.50.*\|אחרי האישור: \|.*200.*האתר.*salon\.example.*\|מוצע\|/,
    );
    const another = /<summary.*?<\/summary>/s.exec(
      cards(await list([waiting()]))[0]!.split("<ul>")[1]!,
    )![0];
    expect(text(another)).not.toContain(he.after);
  });

  it.each(["entry_deleted", "several_entries"] as const)("%s is said in words", async (block) => {
    expect(await list([waiting({ blocks: [block] })])).toContain(he.blocks[block]);
  });

  it("one with a detail missing can only be completed or rejected", async () => {
    const suggested = { weekday: 5, note: "בתיאום" };
    const out = await list([
      waiting({ kind: "hours", after: null, blocks: ["incomplete"], suggested }),
    ]);
    expect(text(out)).toContain("|בתיאום|");
    expect(text(out)).toContain(`|${he.status.incomplete}|`);
    expect(names(out, "a")).toEqual(["השלמה ואישור: יום שישי"]);
    expect(names(out, "button")).toEqual(["דחייה: יום שישי"]);
  });

  // T209 criterion 5 and 13.
  it("those that differ are one card: each value once with its sources, a radio each, one button, and the one that differs from none is in its group", async () => {
    const out = await list([...differing, waiting({ id: proposalId(4) })]);
    expect(out).not.toContain(he.blocks.suggestions_differ);
    expect(conflicts(out)).toHaveLength(1);
    const card = conflicts(out)[0]!;
    expect(text(card.slice(card.indexOf("<h3")))).toMatch(/^\|סתירה\|קיצוץ קצוות\|/);
    expect(text(card)).toContain(catalogues.he.Conflicts.hint);
    expect(radios(card)).toHaveLength(2);
    expect(card).not.toMatch(/checked=""/);
    expect(card.slice(0, card.indexOf("<details")).match(/<button/g)).toHaveLength(1);
    expect(text(card)).toContain(`|${catalogues.he.Conflicts.other}|`);
    // First, before the groups that fold.
    expect(out.indexOf('data-slot="card"')).toBeLessThan(out.indexOf('class="group/group'));
    expect(text(cards(out)[0]!)).toContain("|מחירים|חשוב במיוחד|הצעה אחת|");
  });

  it("the values of a card are told apart, each with its own place, quote and date, kind of date too", async () => {
    const site = { price_amount: "80.00" };
    const file = {
      id: proposalId(3),
      source: "file",
      source_name: "מחירון.pdf",
      source_place: "2",
      quote: "תספורת 90",
      source_date: "2026-11-01",
      source_date_kind: "document",
      after: { ...waiting().after, price_amount: "90.00" },
      suggested: { name: "קיצוץ קצוות", price_kind: "fixed", price_amount: "90.00" },
      disagrees_with: [ONE],
    };
    const out = await list([
      waiting({
        ...site,
        after: { ...waiting().after, ...site },
        disagrees_with: [proposalId(3)],
        blocks: ["suggestions_differ"],
      }),
      waiting({ ...file, blocks: ["suggestions_differ"] }),
    ]);
    const [first, second] = radios(conflicts(out)[0]!);
    expect(first).toContain("80");
    expect(second).toContain("90");
    expect(text(out)).toContain("|מחירון.pdf|");
    expect(text(out)).toContain("|עמ׳ 2|");
    expect(text(out)).toContain("|תספורת 90|");
    expect(text(out)).toContain("תאריך המסמך: נובמבר 2026");
    expect(text(out)).toContain("נקרא ב־4 בדצמבר 2026");
  });

  it("the same fact found twice is one line: one value, both sources, and counted once", async () => {
    const both = [
      waiting({ same_as: [proposalId(5)] }),
      waiting({
        id: proposalId(5),
        same_as: [ONE],
        source: "file",
        source_name: "מחירון.pdf",
        source_place: "1",
        quote: "קיצוץ קצוות 70",
      }),
    ];
    const out = await list(both);
    expect(text(out)).toContain(`|${he.title} · הצעה אחת|`);
    expect(out.match(/<li class="relative/g)).toHaveLength(1);
    // The tab and the stat count it once too.
    const page = html(
      "he",
      await DetailsPage({
        params: Promise.resolve({ locale: "he", id: ID }),
        searchParams: Promise.resolve({}),
      }),
    );
    expect(text(page)).toContain(`|${catalogues.he.Details.tabs.suggestions}|1|`);
    expect(text(out)).toContain(`|${catalogues.he.Conflicts.alsoIn}|`);
    expect(text(out)).toContain("|מחירון.pdf|");
    expect(text(out)).toContain("|קיצוץ קצוות 70|");
    // Decided alone, the other goes with it; chosen, both ids go in one line.
    expect(out.match(/name="also" value="/g)).toHaveLength(1);
    expect(out).toContain(`name="also" value="${proposalId(5)}"`);
    expect(await draw()).toContain(`<input type="hidden" name="proposal"`);
  });

  it("a near name is asked about: 'is it the same?' for each, and 'separate' is the approval", async () => {
    const near = [
      { type: "entry", id: proposalId(7), name: "תספורת גבר" },
      { type: "suggestion", id: proposalId(8), name: "תספורת גברים" },
    ];
    const out = await list([waiting({ blocks: ["similar_name"], similar: near })]);
    const c = catalogues.he.Conflicts;
    expect(text(out)).toContain(`|${c.service.similar}|`);
    expect(text(out)).toContain("|תספורת גבר|, במוח העסקי");
    expect(names(out, "button")).toEqual(
      expect.arrayContaining([
        `${c.service.sameOf.replace("{name}", "תספורת גבר")}`,
        `${c.service.sameOf.replace("{name}", "תספורת גברים")}`,
        c.service.separateOf.replace("{name}", "קיצוץ קצוות"),
      ]),
    );
    expect(out).toContain(`<input type="hidden" name="entry" value="${proposalId(7)}"/>`);
    expect(out).toContain(`<input type="hidden" name="suggestion" value="${proposalId(8)}"/>`);
    expect(names(out, "button")).not.toContain(he.approveOf.replace("{name}", "קיצוץ קצוות"));
    // An employee has the words of an employee; a viewer is not asked.
    const staff = await list([
      waiting({
        kind: "employee",
        blocks: ["similar_name"],
        similar: near,
        after: { name: "דנה" },
        suggested: { name: "דנה" },
      }),
    ]);
    expect(text(staff)).toContain(`|${c.employee.similar}|`);
    expect(
      await list([waiting({ blocks: ["similar_name"], similar: near })], "viewer"),
    ).not.toContain(c.service.similar);
  });

  // T209 review (UX): seven cards must not be seven identical groups, and a tile is one target.
  it("a card is a group named by its heading, its button has a name, and a viewer's card has no group to choose in", async () => {
    const c = catalogues.he.Conflicts;
    const card = conflicts(await list(differing))[0]!;
    const group = /<fieldset[^>]*aria-labelledby="([^"]*)"/.exec(card)?.[1];
    expect(group).toBeTruthy();
    expect(card).toMatch(new RegExp(`<h3 id="${group}"`));
    expect(names(card, "button")).toContain(c.approveChosenOf.replace("{name}", "קיצוץ קצוות"));
    const viewer = conflicts(await list(differing, "viewer"))[0]!;
    expect(viewer).not.toContain("<fieldset");
    expect(viewer).not.toContain("<legend");
    expect(text(viewer)).not.toContain(c.choose);
    expect(viewer).toMatch(/role="group"[^>]*aria-labelledby/);
  });

  it("a near name waits for its answer on the closed line, and its reason is said once, in the box", async () => {
    const near = [{ type: "entry", id: proposalId(7), name: "תספורת גבר" }];
    const one = waiting({ blocks: ["similar_name"], similar: near });
    const out = await list([one]);
    expect(text(out)).toContain(`|${he.status.similar}|`);
    expect(out).not.toContain(he.blocks.similar_name);
    // A viewer has no box to answer in: the reason stays.
    expect(await list([one], "viewer")).toContain(he.blocks.similar_name);
  });

  it("the question of a line of duplicates is answered for the whole line", async () => {
    const near = [{ type: "entry", id: proposalId(7), name: "תספורת גבר" }];
    const out = await list([
      waiting({ blocks: ["similar_name"], similar: near, same_as: [proposalId(3)] }),
      waiting({ id: proposalId(3), blocks: ["similar_name"], similar: near, same_as: [ONE] }),
    ]);
    const form = out.slice(out.indexOf('name="decision" value="link"') - 400);
    expect(form).toContain(`name="also" value="${proposalId(3)}"`);
  });

  it("a description that states another amount than the price shows both and 'worth checking'; none otherwise", async () => {
    const warning = { described: "50.00", price: "80.00" };
    const out = text(await list([waiting({ price_warning: warning })]));
    expect(out).toContain("בתיאור כתוב ₪50, והמחיר ₪80. כדאי לבדוק.");
    expect(text(await list([waiting()]))).not.toContain("כדאי לבדוק.");
    // It is a warning: the suggestion may still go in bulk.
    expect(await list([waiting({ price_warning: warning })])).toContain(
      'aria-label="בחירה: קיצוץ קצוות"',
    );
  });

  it("a value that is not a whole entry is not a radio: it is completed on its own page", async () => {
    const hours = {
      kind: "hours",
      after: null,
      suggested: { weekday: 5, note: "בתיאום" },
    };
    const before = { ...BRAIN.hours[0], weekday: 5, updated_at: SEEN };
    const out = await list([
      waiting({ ...hours, before, blocks: ["incomplete", "replaces_value"] }),
    ]);
    expect(conflicts(out)).toHaveLength(1);
    expect(radios(conflicts(out)[0]!)).toHaveLength(1);
    expect(text(out)).toContain(catalogues.he.Conflicts.notWhole);
  });

  it("more than were read: the card says a value may be missing", async () => {
    shows({ waiting: differing, more: true });
    expect(text(await draw())).toContain(catalogues.he.Conflicts.partial);
    expect(text(await list(differing))).not.toContain(catalogues.he.Conflicts.partial);
  });

  // Criterion 17.
  it("what came from a page is text: no markup and no link; a long quote is folded", async () => {
    const quote = `<img src=x onerror=alert(1)> <a href="https://evil.example">x</a> ‮054 ${"ה".repeat(300)}`;
    const name = "<script>1</script>";
    const out = await list([
      waiting({
        quote,
        source_name: "<i>y</i>",
        after: { ...waiting().after, name },
        suggested: { name, price_kind: "fixed" },
      }),
    ]);
    expect(out).toMatch(/<details><summary.*?<blockquote dir="auto"/s);
    expect(out).toContain(esc(quote));
    expect(out).toContain(`<bdi>${esc(name)}</bdi>`);
    expect(out).toContain('<bdi dir="ltr">salon.example/prices</bdi>');
    expect(out).not.toMatch(/<(img|i|script)\b/);
    expect([...out.matchAll(/<a href="([^"]*)"/g)].map((link) => link[1])).toEqual([
      `${path}/suggestions/${ONE}`,
    ]);
  });

  it("none: a calm line. More than are listed: it says so. They could not be read: neither", async () => {
    expect(text(await list([]))).toBe(`|${he.title}|${he.empty}|`);
    shows({ waiting: [waiting()], more: true });
    const out = await draw();
    expect(text(out)).toContain(`|${he.title} · יותר מ־1 הצעות|`);
    expect(out).toContain("אלה 1 ההצעות הראשונות");
    shows(null);
    expect(await draw()).toBe("");
  });

  it.each(["operator", "viewer"])("%s: sees them all, with no control", async (role) => {
    const out = await list([waiting({ id: proposalId(4) }), replaced(), ...differing], role);
    expect(out).not.toMatch(/<(form|button|input|a)\b/);
    for (const part of [he.hintReadOnly, catalogues.he.Conflicts.hintReadOnly]) {
      expect(out).toContain(part);
    }
    // The cards are there, with each value and the Brain's, and nothing to choose.
    expect(conflicts(out)).toHaveLength(2);
    expect(text(out)).toContain(`|${catalogues.he.Conflicts.brainNow}|`);
  });

  it("English has every word", async () => {
    shows({ waiting: [waiting({ id: proposalId(4) }), replaced(), ...differing], more: true });
    const out = await draw("en");
    expect(text(out)).toContain(catalogues.en.Conflicts.hint);
    expect(text(out)).toContain(`|${catalogues.en.Conflicts.brainNow}|`);
    expect(text(out)).toContain(`|${catalogues.en.Conflicts.other}|`);
    expect(text(out)).toContain("|Select everything that can be approved together (1)|");
    expect(out).not.toContain("Suggestions.");
  });
});

// The message is one, takes the focus, and stands where the suggestion is or was.
describe("what came of a decision", () => {
  const where = { group: "prices", previous: proposalId(2) };
  const say = async (state: object, ones: object[]) => {
    form.state = state;
    const out = await list(ones);
    expect(out.match(/tabindex="-1"/gi)).toHaveLength(1);
    return text(out);
  };

  it.each([
    ["approved", he.approved],
    ["rejected", he.rejected],
    ["decided", he.decided],
    ["settled", catalogues.he.Conflicts.settled],
    ["brainKept", catalogues.he.Conflicts.brainKept],
    ["linkedEntry", catalogues.he.Conflicts.linkedEntry],
    ["linkedSuggestion", catalogues.he.Conflicts.linkedSuggestion],
  ])("%s: after the one before it, which is the last that is left", async (status, words) => {
    const out = await say({ status, id: ONE, ...where }, [replaced(), waiting({ id: OTHER_ID })]);
    expect(out.indexOf(words)).toBeGreaterThan(out.indexOf("תספורת"));
    expect(out.indexOf(words)).toBeLessThan(out.indexOf("|קיצוץ קצוות|"));
  });

  it("the last one of its group, and the last of all: above the list", async () => {
    const state = { status: "approved", id: ONE, group: "hours", previous: "" };
    const out = await say(state, [waiting({ id: OTHER_ID })]);
    expect(out.indexOf(he.approved)).toBeLessThan(out.indexOf("מחירים"));
    expect(await say(state, [])).toContain(`|${he.empty}|${he.approved}|`);
  });

  it.each(Object.entries(he.problems))(
    "%s: in the suggestion, which is still there",
    async (problem, words) => {
      const out = await say({ status: "kept", problem, id: ONE, ...where }, [
        replaced(),
        waiting(),
      ]);
      expect(out).toContain(words);
      expect(out.indexOf(words)).toBeGreaterThan(out.indexOf("|קיצוץ קצוות|"));
    },
  );

  it("what holds the message is open: the group after the first, the line of the suggestion", async () => {
    const policy = { topic: "pets", statement: "אפשר" };
    const pets = waiting({ id: OTHER_ID, kind: "policy", after: policy, suggested: policy });
    const price = waiting({ id: proposalId(6) });
    const after = await say(
      { status: "approved", id: ONE, group: "policies", previous: OTHER_ID },
      [price, pets],
    );
    expect(after).toContain(he.approved);
    form.state = {
      status: "kept",
      problem: "changed",
      id: OTHER_ID,
      group: "policies",
      previous: "",
    };
    shows({ waiting: [price, pets] });
    const groups = cards(await draw());
    expect(groups.map(isOpen)).toEqual([true, true]);
    expect(groups[1]).toMatch(/<details open="" class="group\/row/);
    expect(groups[0]).not.toMatch(/<details open="" class="group\/row/);
  });

  it("many: how many, and each that stayed by name with its reason", async () => {
    const notApproved = [
      { id: proposalId(2), reason: "replaces_value" },
      { id: proposalId(9), reason: "decided" },
    ];
    const out = await say({ status: "many", approved: 2, notApproved }, [replaced()]);
    expect(out).toContain(
      `|אושרו שתי הצעות. הן יגיעו ללקוחות בפרסום הבא.|${he.stayed}|תספורת|: ${he.reasons.replaces_value}|הצעה אחת כבר טופלה בינתיים.|`,
    );
  });

  it("many, refused", async () => {
    expect(await say({ status: "manyKept", problem: "unavailable" }, [waiting()])).toContain(
      `|${he.problems.unavailable}|`,
    );
  });

  it("one that was approved on its own page is said here, to who can approve", async () => {
    jar.approved = true;
    expect(await list([])).toContain(he.approved);
    expect(await list([], "viewer")).not.toContain(he.approved);
  });
});

describe("the page of one suggestion", () => {
  const page = async (proposal: string = ONE) => {
    const params = Promise.resolve({ locale: "he", id: ID, proposal });
    return html("he", await SuggestionPage({ params }));
  };
  const one = async (over: object = {}, role?: string) => {
    shows({ waiting: [replaced({ id: ONE, ...over })] }, role);
    return page();
  };
  const value = (out: string, name: string) =>
    new RegExp(`<input [^>]*name="${name}"[^>]*value="([^"]*)"`).exec(out)?.[1];

  it("the suggestion beside its form, which starts with what approving would make", async () => {
    const out = await one();
    expect(/<h1[^>]*>(.*?)<\/h1>/.exec(out)![1]).toBe("<bdi>תספורת</bdi>");
    expect(out).toContain(`<a href="${path}"`);
    for (const part of [he.before, he.after, "|קיצוץ קצוות – 70 ₪|"]) {
      expect(text(out)).toContain(part);
    }
    expect(value(out, "price_amount")).toBe("200");
    expect(value(out, "proposal")).toBe(ONE);
    expect(value(out, "seen")).toBe(SEEN);
    expect(value(out, "form")).toBe("services");
    const params = Promise.resolve({ locale: "he", id: ID, proposal: ONE });
    expect(await generateMetadata({ params })).toEqual({ title: he.pageTitle });
  });

  it("a day and a policy: which one it is goes along, unseen", async () => {
    const day = { weekday: 2, is_closed: true };
    const hours = await one({ kind: "hours", before: null, after: day, suggested: day });
    expect(value(hours, "weekday")).toBe("2");
    expect(hours).toContain('name="opens_at"');
    const policy = { topic: "pets", statement: "אפשר" };
    const pets = await one({ kind: "policy", before: null, after: policy, suggested: policy });
    expect(value(pets, "topic")).toBe("pets");
    expect(pets).toMatch(/<textarea[^>]*name="statement"[^>]*>אפשר</);
  });

  it("an error of a field is at the field", async () => {
    form.state = { status: "refused", problem: null, fields: { name: "nameTaken" }, changed: {} };
    const out = await one();
    expect(/<input [^>]*name="name"[^>]*>/.exec(out)![0]).toContain('aria-invalid="true"');
    expect(out).toContain(catalogues.he.DetailsForm.problems.nameTaken);
  });

  // T209: the other values of the set are beside the form, and close with it.
  it("a suggestion of a set that differs shows the other values and sends their ids with the save", async () => {
    const other = proposalId(3);
    const mine = replaced({ id: ONE, disagrees_with: [other], same_as: [proposalId(4)] });
    const there = waiting({
      id: other,
      source: "file",
      source_name: "מחירון.pdf",
      quote: "תספורת 90",
      disagrees_with: [ONE],
    });
    const dup = waiting({
      id: proposalId(4),
      same_as: [ONE],
      disagrees_with: [other],
      source_name: "x.example",
    });
    shows({ waiting: [mine, there, dup] });
    const out = await page();
    const c = catalogues.he.Conflicts;
    expect(text(out)).toContain(`|${c.otherValues}|${c.otherValuesHint}|`);
    expect(text(out)).toContain("|מחירון.pdf|");
    expect(text(out)).toContain("|תספורת 90|");
    // Its own duplicate's place is there too, as "also found in".
    expect(text(out)).toContain(`|${c.alsoIn}|`);
    expect([...out.matchAll(/name="also" value="([^"]*)"/g)].map((found) => found[1])).toEqual([
      proposalId(4),
      other,
    ]);
  });

  it("one that is in no set has nothing else to show, and a viewer is not asked to close anything", async () => {
    expect(await one()).not.toContain(catalogues.he.Conflicts.otherValues);
    expect(await one()).not.toContain('name="also"');
  });

  it("one that does not wait any more, or is not of this business: it says so, with a way back", async () => {
    shows({ waiting: [waiting({ id: OTHER_ID })] });
    const out = await page();
    expect(text(out)).toContain(`|${he.handled}|${he.handledText}|${he.back}|`);
    expect(out).not.toContain("<form");
  });

  it("there are more than were read, and it is not among them: that, and not that it was handled", async () => {
    shows({ waiting: [waiting({ id: OTHER_ID })], more: true });
    const out = text(await page());
    expect(out).toContain(`|${he.notShown}|${he.notShownText}|${he.back}|`);
    expect(out).not.toContain(he.handled);
  });

  it("an address that is no id is not found", async () => {
    shows({ waiting: [] });
    await expect(page("x")).rejects.toEqual(
      expect.objectContaining({ digest: "NEXT_HTTP_ERROR_FALLBACK;404" }),
    );
  });

  it("it cannot be read: that, and not that it was handled, with a retry of the page", async () => {
    shows(null);
    const out = await page(ONE.toUpperCase());
    expect(text(out)).toContain(`|${he.loadError}|`);
    expect(out).toContain(`href="${path}/suggestions/${ONE}"`);
    expect(out).not.toContain(he.handled);
    api.readBrain.mockResolvedValue({ status: "error" });
    expect(text(await page())).toContain(`|${catalogues.he.Dashboard.loadError}|`);
  });

  it.each(["operator", "viewer"])("%s: the suggestion, and no form", async (role) => {
    const out = await one({}, role);
    expect(out).not.toMatch(/<(form|button|input)\b/);
    expect(text(out)).toContain(he.before);
    expect(out).toContain(catalogues.he.Details.readOnly);
  });
});
