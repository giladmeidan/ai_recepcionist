// What was suggested, on the first page of the Business Brain and on a page of its own (T201 criteria 14, 16, 17).
// Choosing, the focus and the keyboard need a browser: tests/e2e/suggestions.spec.ts.
import { createTranslator } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { BRAIN } from "../../../../../test-support/brain";
import { catalogues, esc, html, ID, OTHER_ID, view } from "../../../../../test-support/businesses";
import {
  change,
  ME,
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
vi.mock("../../../../../business/publish-action", () => ({ publishAction: vi.fn() }));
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
      "|מחירים|חשוב במיוחד|שתי הצעות|",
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

  it("one that replaces a price: before and after, why it is alone, and what an approval was shown", async () => {
    const out = await list([replaced({ confidence: "check" })]);
    expect(text(out)).toMatch(/\|כתוב עכשיו\|[^|]*180\.50.*\|אחרי האישור\|[^|]*200/s);
    expect(text(out)).toContain(`|${he.alone} ${he.blocks.replaces_value}|`);
    expect(text(out)).toContain(`|${he.status.conflict}|`);
    expect(text(out)).toContain(`|${he.confidence.check}|`);
    expect(out).toContain(`<input type="hidden" name="seen" value="${SEEN}"/>`);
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
      cards(await list([replaced()]))[0]!.split("<ul>")[1]!,
    )![0];
    expect(text(line)).toMatch(
      /\|תספורת\|.*180\.50.*\|אחרי האישור: \|.*200.*האתר.*salon\.example.*\|סתירה\|/,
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

  it("those that differ are side by side, say so once, and no two controls have one name", async () => {
    const out = await list([...differing, waiting({ id: proposalId(4) })]);
    expect(text(out)).toContain(`|שתי הצעות שונות לאותו פרט|${he.differHint}|`);
    expect(out).not.toContain(he.blocks.suggestions_differ);
    // First, a card of their own, before the groups that fold; the one that differs from none is in its group.
    expect(conflicts(out)).toHaveLength(1);
    const card = conflicts(out)[0]!;
    expect(text(card.slice(card.indexOf("<h3")))).toMatch(/^\|סתירה\|קיצוץ קצוות\|/);
    expect(out.indexOf('data-slot="card"')).toBeLessThan(out.indexOf('class="group/group'));
    expect(out.match(/<li class="flex min-w-0 flex-col gap-3 rounded-lg/g)).toHaveLength(2);
    expect(text(cards(out)[0]!)).toContain("|מחירים|חשוב במיוחד|הצעה אחת|");
    const all = ["a", "button", "input"].flatMap((tag) => names(out, tag));
    expect(all).toContain("אישור: קיצוץ קצוות, הצעה 1 מתוך 3");
    expect(all).toHaveLength(3 * 3 + 1);
    expect(new Set(all).size).toBe(all.length);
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
    for (const part of [he.hintReadOnly, he.differHintReadOnly, he.before]) {
      expect(out).toContain(part);
    }
    expect(text(out)).toContain(`|${he.blocks.replaces_value}|`);
  });

  it("English has every word", async () => {
    shows({ waiting: [waiting(), replaced(), ...differing], more: true });
    const out = await draw("en");
    expect(out).toContain(catalogues.en.Suggestions.blocks.replaces_value);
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
    const after = await say(
      { status: "approved", id: ONE, group: "policies", previous: OTHER_ID },
      [replaced(), pets],
    );
    expect(after).toContain(he.approved);
    form.state = {
      status: "kept",
      problem: "changed",
      id: OTHER_ID,
      group: "policies",
      previous: "",
    };
    shows({ waiting: [replaced(), pets] });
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
