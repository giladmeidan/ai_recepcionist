// The publish screen (T307): what it draws for each state of the view (never published, unchanged, blocked, ready)
// and for each role, in both languages, and what each answer of its publish and restore says. The app has no DOM test
// environment, so what a click does is covered where it can be: the pure rule of the button here, the answers of the
// actions in `business/publish-action.test.ts`, the real browser in `tests/e2e/publish.spec.ts`.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  catalogues,
  esc,
  html,
  ID,
  view as business,
} from "../../../../../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  getBusiness: vi.fn(),
  readPublishView: vi.fn(),
  readOverview: vi.fn(),
}));
vi.mock("../../../../../api/businesses", () => ({ getBusiness: api.getBusiness }));
vi.mock("../../../../../api/snapshots", () => ({ readPublishView: api.readPublishView }));
vi.mock("../../../../../api/simulation", () => ({ readOverview: api.readOverview }));
vi.mock("../../../../../simulation/actions", () => ({
  readRunAction: vi.fn(),
  startRunAction: "START_RUN",
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ refresh: vi.fn() }),
}));
const actions = vi.hoisted(() => ({
  publish: { status: "idle" } as unknown,
  rollback: { status: "idle" } as unknown,
  pending: false,
}));
vi.mock("../../../../../business/publish-action", () => ({ publishAction: "PUBLISH" }));
vi.mock("../../../../../business/rollback-action", () => ({ rollbackAction: "ROLLBACK" }));
// What each action's last answer was, by the action it was made with.
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useActionState: (action: unknown) => [
    action === "PUBLISH" ? actions.publish : actions.rollback,
    action,
    action === "ROLLBACK" && actions.pending,
  ],
}));
vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale, namespace }: { locale: "he" | "en"; namespace: "Publish" }) => {
    const group = catalogues[locale][namespace] as unknown as Record<string, string>;
    return (key: string) => group[key];
  },
}));

import { approvalOf, publishEnabled } from "../../../../../components/publish-panel";
import PublishPage, { generateMetadata } from "./page";

const HASH = "c".repeat(64);
const params = (locale: string) => ({ params: Promise.resolve({ locale, id: ID }) });
const draw = async (locale: "he" | "en") => html(locale, await PublishPage(params(locale)));

const gate = (id: string, over: object = {}) => ({
  id,
  passed: true,
  items: [],
  apart: [],
  ...over,
});
const PASSED = [
  "document",
  "critical_facts",
  "critical_conflicts",
  "handoff",
  "calendar",
  "whatsapp",
  "simulation",
].map((id) => gate(id));
const entry = (version: number, over: object = {}) => ({
  version,
  is_live: false,
  published_at: "2026-12-01T10:00:00Z",
  published_by_you: true,
  ...over,
});
const LIVE = { version: 2, published_at: "2026-12-03T10:00:00Z", published_by_you: true };
const VIEW = {
  draft_hash: HASH,
  next_version: 3,
  live: LIVE,
  unchanged: false,
  gates: PASSED,
  changes: {
    rows: [
      {
        kind: "changed",
        section: "hours.weekly",
        item: "friday",
        field: "closes_at",
        before: "14:00",
        after: "13:00",
      },
      {
        kind: "added",
        section: "services",
        item: "תספורת ילדים",
        field: "price.amount",
        before: null,
        after: "60",
      },
      {
        kind: "removed",
        section: "faqs",
        item: "יש חניה?",
        field: "answer",
        before: "כן",
        after: null,
      },
      {
        kind: "changed",
        section: "preferences",
        item: null,
        field: "reply_length",
        before: "balanced",
        after: "short",
      },
    ],
  },
  history: [entry(2, { is_live: true }), entry(1, { published_by_you: false })],
  history_truncated: false,
};
// The view as the API gives it once `version` is the live one.
const liveIs = (version: number) => ({
  live: { ...LIVE, version },
  history: [3, 2, 1].map((one) => entry(one, { is_live: one === version })),
});
const shows = (over: object = {}, role = "owner") => {
  api.getBusiness.mockResolvedValue({ status: "ok", business: business({ role }) });
  api.readPublishView.mockResolvedValue({ status: "ok", view: { ...VIEW, ...over } });
};

beforeEach(() => {
  vi.clearAllMocks();
  actions.publish = { status: "idle" };
  actions.rollback = { status: "idle" };
  actions.pending = false;
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.readOverview.mockResolvedValue({ status: "ok", overview: { latest_on_draft: null } });
  shows();
});

describe("publishEnabled: the button's rule", () => {
  const approval = approvalOf(HASH, 2);
  const ok = { mayPublish: true, ready: true, unchanged: false, approval, approved: approval };
  it("needs the owner, every gate, something to publish and the box ticked for what is on screen", () => {
    expect(publishEnabled(ok)).toBe(true);
    expect(publishEnabled({ ...ok, mayPublish: false })).toBe(false);
    expect(publishEnabled({ ...ok, ready: false })).toBe(false);
    expect(publishEnabled({ ...ok, unchanged: true })).toBe(false);
    expect(publishEnabled({ ...ok, approved: null })).toBe(false);
  });

  it("a ticked box does not carry over to another draft, or to the same one after a restore", () => {
    // The draft changed after the box was ticked: it is a new draft, and the box is to be ticked again.
    expect(publishEnabled({ ...ok, approval: approvalOf("d".repeat(64), 2) })).toBe(false);
    // Version 1 was restored: the same draft is read against another live version.
    expect(publishEnabled({ ...ok, approval: approvalOf(HASH, 1) })).toBe(false);
  });
});

describe.each(["he", "en"] as const)("the publish screen in %s", (locale) => {
  const m = catalogues[locale];
  const prefix = locale === "he" ? "" : "/en";
  const at = (id: string) => `href="${prefix}/businesses/${ID}${id}"`;
  const button = (out: string) => /<button[^>]*type="submit"[^>]*>/.exec(out)![0];

  it("has its own title", async () => {
    expect(await generateMetadata(params(locale))).toEqual({ title: m.Publish.pageTitle });
  });

  it("a draft that is ready: the live version, every gate passed, the rows with before and after, the box", async () => {
    const out = await draw(locale);
    expect(out).toContain(esc(m.Publish.liveVersion.replace("{version}", "2")));
    expect(out).toContain(esc(m.Publish.draftNext.replace("{version}", "3")));
    expect(out).toContain(
      esc(m.Publish.gates.summary.replace("{passed}", "7").replace("{total}", "7")),
    );
    expect([...out.matchAll(/data-gate="[a-z_]+" data-passed="true"/g)]).toHaveLength(7);
    // The four rows, by what happened to them, with the codes in words.
    expect([...out.matchAll(/<tr data-kind="(\w+)"/g)].map((row) => row[1])).toEqual([
      "changed",
      "added",
      "removed",
      "changed",
    ]);
    const rows = out.slice(out.indexOf("<tbody>"), out.indexOf("</tbody>"));
    for (const text of [
      m.Playground.facts.days.friday,
      m.Publish.changes.fields.closes_at,
      m.Publish.changes.fields.price_amount,
      m.Publish.changes.values.balanced,
      m.Publish.changes.values.short,
    ]) {
      expect(rows).toContain(esc(text));
    }
    expect(rows).toContain("14:00");
    expect(rows).toContain("13:00");
    expect(out).toContain(esc(m.Publish.action.confirm));
    // Not pressable before the box is ticked.
    expect(button(out)).toContain("disabled");
    expect(out).toContain(esc(m.Publish.action.submit.replace("{version}", "3")));
    expect(out).toContain(at("/playground"));
    expect(out).toContain(`>${esc(m.Publish.action.try)}</a>`);
  });

  it("offers the short test of a small change, or says why not, while the simulation's condition is not met (T369)", async () => {
    const untested = [
      ...PASSED.slice(0, 6),
      gate("simulation", { passed: false, items: ["simulation_stale"] }),
    ];
    const short = (why_not: string | null) =>
      api.readOverview.mockResolvedValue({
        status: "ok",
        overview: {
          latest_on_draft: null,
          can_run: true,
          short: { why_not, base_version: 2, scenarios: [] },
        },
      });
    shows({ gates: untested });
    short(null);
    expect(await draw(locale)).toContain(esc(m.Simulation.short.run));
    short("too_many_changes");
    const refused = await draw(locale);
    expect(refused).toContain(esc(m.Simulation.short.why.too_many_changes));
    expect(refused).not.toContain(esc(m.Simulation.short.run));
    // Nothing was published: there is no change to speak of.
    shows({ gates: untested, live: null, changes: null, history: [], next_version: 1 });
    expect(await draw(locale)).not.toContain('id="short-test"');
    // The condition is met: the simulation is not even read.
    vi.clearAllMocks();
    session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
    shows();
    expect(await draw(locale)).not.toContain('id="short-test"');
    expect(api.readOverview).not.toHaveBeenCalled();
  });

  it("says on the card that nobody works at any time, and promises none (T387)", async () => {
    shows({ gates: [...PASSED.slice(0, 6), gate("simulation", { passed: false, items: [] })] });
    const shown = async (nobody_works: boolean) => {
      api.readOverview.mockResolvedValue({
        status: "ok",
        overview: {
          latest_on_draft: null,
          can_run: true,
          nobody_works,
          short: { why_not: "nobody_works_then", base_version: 2, scenarios: [] },
        },
      });
      return draw(locale);
    };
    const all = await shown(true);
    expect(all).toContain(esc(m.Simulation.short.nobodyAtAll));
    expect(all).not.toContain(esc(m.Simulation.short.why.nobody_works_then));
    expect(await shown(false)).toContain(esc(m.Simulation.short.why.nobody_works_then));
  });

  it("never published: no table to compare with, the first version's words, an empty history", async () => {
    shows({ live: null, changes: null, history: [], next_version: 1 });
    const out = await draw(locale);
    expect(out).toContain(esc(m.Publish.never));
    expect(out).toContain(esc(m.Publish.changes.first));
    expect(out).toContain(esc(m.Publish.changes.firstTitle));
    expect(out).toContain(esc(m.Publish.action.firstConfirm));
    expect(out).toContain(esc(m.Publish.history.empty));
    expect(out).not.toContain("<tbody>");
  });

  it("every coded value of the table is worded, no raw code or list reaches it, and a missing value is read out", async () => {
    const row = (field: string, before: string | null, after: string | null, over = {}) => ({
      kind: "changed",
      section: "preferences",
      item: null,
      field,
      before,
      after,
      ...over,
    });
    const cfg = { section: "configuration" };
    shows({
      changes: {
        rows: [
          row("is_closed", "true", "false", { section: "hours.dates", item: "2027-04-22" }),
          row("statement", null, "חינם", { kind: "added", section: "policies", item: "parking" }),
          row("topic", "cancellation", "pets", { section: "policies", item: "pets" }),
          row("category", "hair_salon", "barbershop", { section: "business" }),
          row("languages", "he", "he, en"),
          row("price.kind", "from", "on_consultation", { section: "services", item: "צבע" }),
          row("price.currency", null, "ILS", { kind: "added", section: "services", item: "צבע" }),
          row("handoff_rules[complaint].action", "hand_off", "take_message", cfg),
          row("handoff_rules[booking_failed].action", null, "hand_off", { ...cfg, kind: "added" }),
          row("book", "false", "true", cfg),
          row("take_message", "true", "true", cfg),
          row("outside_hours", "as_usual", "message_only", cfg),
          row("handoff_rules", "x", "more words", { section: "preferences" }),
        ],
      },
    });
    const out = await draw(locale);
    const section = out.slice(
      out.indexOf('id="publish-changes"'),
      out.indexOf('id="publish-history"'),
    );
    const text = section.replace(/<[^>]*>/g, " ");
    expect(text).not.toMatch(
      /is_closed|price_kind|price\.|ILS|handoff_rules|hand_off|take_message|outside_hours|message_only|as_usual|complaint|booking_failed|on_consultation|hair_salon|barbershop|cancellation|\[|\]|{|2027-04-22/,
    );
    for (const word of [
      m.Playground.facts.topics.pets,
      m.Playground.facts.topics.cancellation,
      m.Categories.barbershop,
      // T301's own words of the rule screen: the case, the action, the switch, "message only", the section.
      m.Receptionist.configuration.rules.actions.take_message,
      m.Receptionist.configuration.rules.conditions.complaint,
      m.Receptionist.configuration.rules.conditions.booking_failed,
      m.Receptionist.configuration.book.label,
      m.Receptionist.configuration.on,
      m.Receptionist.configuration.always,
      m.Receptionist.configuration.outside.label,
      m.Receptionist.configuration.outside.options.message_only,
      m.Receptionist.configuration.changeTitle,
      m.Receptionist.handoff.label,
      m.Publish.changes.values.on_consultation,
      m.Publish.changes.values.ILS,
      m.Publish.changes.fields.price_kind,
      m.Publish.changes.fields.price_currency,
    ]) {
      expect(text).toContain(esc(word));
    }
    // No value is "—" for a screen reader: the words say there is none.
    expect(section).toContain(`<span class="sr-only">${esc(m.Publish.changes.noValue)}</span>`);
  });

  it("walks every enum the snapshot can carry: no value of any of them reaches the table as a code", async () => {
    // The committed JSON Schema lists every enum of the document. A new one is in no row below until it is worded
    // and added here, so this test fails for it (the next code to leak is found by a test, not by the owner).
    const schema = JSON.parse(
      readFileSync(
        resolve(process.cwd(), "../../packages/domain-schemas/snapshot-v2.schema.json"),
        "utf8",
      ),
    ) as { $defs: Record<string, { enum?: string[] }> };
    const enums = Object.entries(schema.$defs).filter(([, def]) => def.enum !== undefined);
    // How each enum reaches a row (as `snapshots/changes.py` makes it), or null: it never does.
    const row = (
      section: string,
      field: string,
      item: string | null,
      before: string | null,
      after: string | null,
    ) => ({
      kind: "changed",
      section,
      item,
      field,
      before,
      after,
    });
    const where: Record<string, ((code: string) => ReturnType<typeof row>) | null> = {
      Category: (c) => row("business", "category", null, c, c),
      PriceKind: (c) => row("services", "price.kind", "x", c, c),
      ReplyLength: (c) => row("preferences", "reply_length", null, c, c),
      PolicyTopic: (c) => row("policies", "topic", c, c, c),
      Weekday: (c) => row("hours.weekly", "closes_at", c, "09:00", "10:00"),
      OutsideHours: (c) => row("configuration", "outside_hours", null, c, c),
      RuleAction: (c) => row("configuration", "handoff_rules[complaint].action", null, c, c),
      // The condition is the rule's name, in the field.
      HandoffCondition: (c) =>
        row("configuration", `handoff_rules[${c}].action`, null, "hand_off", "take_message"),
      // Who stands behind a fact is bookkeeping: the API never makes a row of it (`test_snapshot_changes.py`).
      Source: null,
    };
    expect(enums.map(([name]) => name).sort()).toEqual(Object.keys(where).sort());
    const rows = enums.flatMap(([name, def]) => {
      const make = where[name];
      return !make ? [] : def.enum!.map(make);
    });
    // The one constant of the document: the currency.
    rows.push({
      kind: "added",
      section: "services",
      item: "x",
      field: "price.currency",
      before: null,
      after: "ILS",
    });
    shows({ changes: { rows } });
    const out = await draw(locale);
    // From the rows on: the card's own title says "from version 2".
    const text = out
      .slice(out.indexOf('<ul class="border-t sm:hidden"'), out.indexOf('id="publish-history"'))
      .replace(/<[^>]*>/g, " ");
    const codes = [...enums.flatMap(([name, def]) => (!where[name] ? [] : def.enum!)), "ILS"];
    for (const code of codes) {
      expect(text, code).not.toMatch(new RegExp(`(^|[^A-Za-z])${code}([^A-Za-z]|$)`));
    }
  });

  it("below sm the changes and the history are stacked cards, one for each row, the table from sm up", async () => {
    const out = await draw(locale);
    expect([...out.matchAll(/<li data-kind="(\w+)"/g)]).toHaveLength(4);
    expect([...out.matchAll(/<li data-version="(\d+)"/g)].map((card) => card[1])).toEqual([
      "2",
      "1",
    ]);
    expect(out.match(/<ul class="border-t sm:hidden"/g)).toHaveLength(2);
    expect(out.match(/<div class="hidden sm:block">/g)).toHaveLength(2);
    // The same scroll box as the facts' table, named by the card's heading and reachable by keyboard.
    expect(out).toMatch(/role="region" aria-labelledby="publish-changes" tabindex="0"/);
  });

  it("the test chat is offered only when a version is live, and promises nothing before", async () => {
    const live = await draw(locale);
    expect(live).toContain(`>${esc(m.Publish.action.try)}</a>`);
    shows({ live: null, changes: null, history: [], next_version: 1 });
    const never = await draw(locale);
    expect(never).not.toContain(esc(m.Publish.action.try));
    expect(never).not.toContain(at("/playground"));
  });

  it("a long list of missing facts shows the first eight and counts the rest", async () => {
    const items = Array.from({ length: 12 }, (_, n) => `hours.f${n}`);
    shows({ gates: [gate("critical_facts", { passed: false, items })] });
    const out = await draw(locale);
    const list = out.slice(out.indexOf('data-gate="critical_facts"'));
    expect(list.match(/<li>/g)).toHaveLength(8);
    expect(list).toContain(locale === "he" ? "ועוד 4 פרטים" : "and 4 more items");
  });

  it("a document that is too large links to the Brain, where it is shortened", async () => {
    shows({ gates: [gate("document", { passed: false, items: ["document_too_large"] })] });
    const out = await draw(locale);
    expect(out).toContain(esc(m.Publish.gates.document.toDetails));
    expect(out).toContain(`href="${prefix}/businesses/${ID}/details"`);
  });

  it("the disabled button is tied to the words that say why", async () => {
    shows({ gates: [gate("document", { passed: false, items: ["no_services"] })] });
    const out = await draw(locale);
    expect(button(out)).toContain('aria-describedby="publish-why"');
    expect(out).toMatch(/<p id="publish-why" class="[^"]*text-muted-foreground/);
  });

  // T363: nothing waits also when the draft differs only in what the table does not show (no row).
  it.each([
    ["the live version's own draft", { unchanged: true, changes: { rows: [] } }],
    ["no row of difference", { unchanged: false, changes: { rows: [] } }],
  ])("nothing waiting (%s): one line, no conditions, changes, box or button", async (_, over) => {
    // The simulation gate is stale all the same: it is no news when there is nothing to publish.
    shows({ ...over, gates: [gate("simulation", { passed: false, items: ["simulation_stale"] })] });
    const out = await draw(locale);
    expect(out).toContain(esc(m.Publish.nothingWaiting.replace("{version}", "2")));
    expect(out).not.toContain(esc(m.Publish.draftNext.replace("{version}", "3")));
    expect(out).not.toContain("data-gate=");
    expect(out).not.toContain(esc(m.Publish.gates.failed));
    expect(out).not.toContain('id="publish-changes"');
    expect(out).not.toContain(esc(m.Publish.action.title.replace("{version}", "3")));
    expect(out).not.toContain('type="checkbox"');
    expect(out).not.toContain('type="submit"');
    expect(out).not.toContain(esc(m.Publish.action.blocked));
    expect(out).not.toContain('data-tone="warning"');
    // The history, the test chat and the two regions of what a publish said stay.
    expect(out).toContain(esc(m.Publish.history.title));
    expect(out).toContain(`>${esc(m.Publish.action.try)}</a>`);
    expect(out).toMatch(/<div role="alert"[^>]*><\/div><p role="status"/);
    expect(api.readOverview).not.toHaveBeenCalled();
  });

  it("nothing waiting and a connection to renew: a warning with the gate's sentence and its link", async () => {
    shows({
      unchanged: true,
      changes: { rows: [] },
      gates: [
        gate("calendar", { passed: false, items: ["calendar_needs_reconnect"] }),
        gate("whatsapp", { passed: false, items: ["whatsapp_needs_reconnect"] }),
      ],
    });
    const out = await draw(locale);
    expect(out.match(/data-tone="warning"/g)).toHaveLength(2);
    expect(out).toContain(esc(m.Publish.gates.calendar.items.calendar_needs_reconnect));
    expect(out).toContain(esc(m.Publish.gates.whatsapp.items.whatsapp_needs_reconnect));
    expect(out.split(at("/integrations"))).toHaveLength(3);
    expect(out).not.toContain(esc(m.Publish.gates.failed));
    expect(out).not.toContain("data-gate=");
  });

  it("after the publish: nothing waits, and what the publish said is there to be focused", async () => {
    actions.publish = { status: "published", version: 3 };
    shows({ ...liveIs(3), unchanged: true, changes: { rows: [] } });
    const out = await draw(locale);
    const said = esc(m.Publish.result.done.replace("{version}", "3"));
    expect(out).toMatch(new RegExp(`<p role="status"[^>]*tabindex="-1"[^>]*>.*?${said}</p>`));
  });

  it("a running simulation: neutral 'running' and not 'failed', and the page reads the run to follow", async () => {
    shows({ gates: [gate("simulation", { passed: false, items: ["simulation_running"] })] });
    const out = await draw(locale);
    expect(out).toContain(esc(m.Publish.gates.running));
    expect(out).not.toContain(esc(m.Publish.gates.failed));
    expect(api.readOverview).toHaveBeenCalledTimes(1);
    // No run came back to follow, so the page does not pretend that it follows one.
    expect(out).toContain("data-poll-failed");
  });

  it("a running simulation that is followed: no word that it cannot refresh", async () => {
    shows({ gates: [gate("simulation", { passed: false, items: ["simulation_running"] })] });
    api.readOverview.mockResolvedValue({
      status: "ok",
      overview: { latest_on_draft: { id: "run-1" } },
    });
    expect(await draw(locale)).not.toContain("data-poll-failed");
  });

  it("a refused publish is not said once what it points at is gone", async () => {
    // The change was undone meanwhile: nothing waits, and that is what is said.
    actions.publish = { status: "refused", refusal: { reason: "changed" } };
    shows({ ...liveIs(3), unchanged: true, changes: { rows: [] } });
    let out = await draw(locale);
    expect(out).not.toContain(esc(m.Publish.result.changed));
    expect(out).toContain(esc(m.Publish.result.unchanged.replace("{version}", "3")));
    // The conditions pass now: none is marked, so the refusal has nothing to point at.
    actions.publish = { status: "refused", refusal: { reason: "gates", gates: [] } };
    shows();
    out = await draw(locale);
    expect(out).not.toContain(esc(m.Publish.result.refused));
  });

  it("no simulation is running: the overview is not read", async () => {
    await draw(locale);
    expect(api.readOverview).not.toHaveBeenCalled();
  });

  it("a gate that is not passed: what stops it, where to fix it, the box and the button off", async () => {
    shows({
      gates: [
        gate("document", { passed: false, items: ["no_services", "no_weekly_hours"] }),
        gate("critical_facts", {
          passed: false,
          items: ["location.phone", "hours.friday"],
          apart: ["policies.deposit"],
        }),
        gate("critical_conflicts", { passed: false, items: ["services.prices"] }),
        gate("handoff", { passed: false, items: ["handoff_off", "no_handoff_rule"] }),
        gate("calendar", { passed: false, items: ["calendar_needs_reconnect"] }),
        gate("whatsapp", { passed: false, items: ["whatsapp_needs_reconnect"] }),
        gate("simulation", {
          passed: false,
          items: ["simulation_below_mark:7/9", "simulation_safety_failed:service.abc"],
        }),
      ],
    });
    const out = await draw(locale);
    expect([...out.matchAll(/data-gate="[a-z_]+" data-passed="false"/g)]).toHaveLength(7);
    expect(out).toContain(
      esc(m.Publish.gates.summary.replace("{passed}", "0").replace("{total}", "7")),
    );
    for (const text of [
      m.Publish.gates.document.no_services,
      m.Publish.gates.document.no_weekly_hours,
      m.Catalog.location.phone.label,
      m.Catalog.hours.friday.label,
      m.Catalog.services.prices.label,
      m.Publish.gates.handoff.items.handoff_off,
      m.Publish.gates.handoff.items.no_handoff_rule,
      m.Publish.gates.calendar.title,
      m.Publish.gates.calendar.items.calendar_needs_reconnect,
      m.Publish.gates.whatsapp.title,
      m.Publish.gates.whatsapp.items.whatsapp_needs_reconnect,
      m.Publish.gates.whatsapp.hint,
      m.Publish.gates.simulation.title,
      m.Publish.gates.simulation.items.simulation_below_mark
        .replace("{passed}", "7")
        .replace("{total}", "9"),
      m.Publish.gates.simulation.items.simulation_safety_failed.replace(
        "{scenario}",
        m.Publish.gates.simulation.scenarios.service,
      ),
      m.Publish.gates.simulation.toSimulation,
      m.Publish.gates.simulation.toScenario.replace(
        "{scenario}",
        m.Publish.gates.simulation.scenarios.service,
      ),
      // Said to be none: passes, and is listed apart.
      m.Publish.gates.apartTitle,
      m.Catalog.policies.deposit.label,
      m.Publish.action.blocked,
    ]) {
      expect(out).toContain(esc(text));
    }
    // Each failing gate links to where it is put right.
    const links = [...out.matchAll(/<a href="([^"]*)"/g)].map((link) => link[1]);
    for (const target of [
      `${prefix}/businesses/${ID}/details/services`,
      `${prefix}/businesses/${ID}/details/hours`,
      `${prefix}/businesses/${ID}/setup`,
      `${prefix}/businesses/${ID}/details`,
      `${prefix}/businesses/${ID}/receptionist#receptionist-permissions`,
      `${prefix}/businesses/${ID}/integrations`,
      `${prefix}/businesses/${ID}/simulation`,
      // The scenario of the failed safety check has its own link, not only its kind's name.
      `${prefix}/businesses/${ID}/simulation?scenario=service.abc`,
    ]) {
      expect(links).toContain(target);
    }
    expect(out).toMatch(/<input[^>]*type="checkbox"[^>]*disabled/);
    expect(button(out)).toContain("disabled");
  });

  it.each([
    ["simulation_missing", m.Publish.gates.simulation.items.simulation_missing],
    ["simulation_stale", m.Publish.gates.simulation.items.simulation_stale],
    ["simulation_running", m.Publish.gates.simulation.items.simulation_running],
  ])("the simulation gate says %s in words and links to the simulation", async (item, words) => {
    shows({ gates: [gate("simulation", { passed: false, items: [item] })] });
    const out = await draw(locale);
    expect(out).toContain(esc(words));
    expect(out).toContain(`href="${prefix}/businesses/${ID}/simulation"`);
    expect(out).not.toContain(item);
  });

  it("a whole price is said without its .00, and any other as it is (T385)", async () => {
    const price = (before: string, after: string) => ({
      kind: "changed",
      section: "services",
      item: "פן",
      field: "price.amount",
      before,
      after,
    });
    shows({ changes: { rows: [price("100.00", "110.00"), price("99.90", "1200")] } });
    const out = await draw(locale);
    for (const text of ["100", "110", "99.90", "1200"]) {
      expect(out).toContain(`>${text}</bdi>`);
    }
    expect(out).not.toContain(".00</bdi>");
  });

  it("a failed scenario of a short test is named and linked (T369)", async () => {
    shows({
      gates: [
        gate("simulation", {
          passed: false,
          items: ["simulation_short_failed:booking_free.sunday"],
        }),
      ],
    });
    const out = await draw(locale);
    const { items, scenarios } = m.Publish.gates.simulation;
    expect(out).toContain(
      esc(items.simulation_short_failed.replace("{scenario}", scenarios.booking_free)),
    );
    expect(out).toContain(`/businesses/${ID}/simulation?scenario=booking_free.sunday`);
    expect(out).not.toContain(esc(m.Publish.gates.unknownItem));
  });

  it("after a short test that failed the two ways on are said, and only then (T385)", async () => {
    const after = async (
      item: string,
      latest: Record<string, unknown>,
      why_not: string | null = null,
    ) => {
      const last = { scope: "short", state: "finished", passed: 4, scenario_count: 5, ...latest };
      api.readOverview.mockResolvedValue({
        status: "ok",
        overview: {
          latest_on_draft: { id: ID, generator_version: "scenarios-v2-short-v2", ...last },
          can_run: true,
          short: { why_not, base_version: 2, scenarios: [] },
        },
      });
      shows({ gates: [gate("simulation", { passed: false, items: [item] })] });
      return (await draw(locale)).includes(esc(m.Publish.gates.simulation.afterShort));
    };
    expect(await after("simulation_short_failed:booking_free", {})).toBe(true);
    expect(await after("simulation_safety_failed:booking_busy", {})).toBe(true);
    expect(await after("simulation_safety_failed:booking_busy", { scope: "full" })).toBe(false);
    expect(await after("simulation_running", { state: "running", passed: 0 })).toBe(false);
    expect(await after("simulation_stale", { passed: 5 })).toBe(false);
    // No second short test now: the card under it says why, and the line does not offer one.
    expect(await after("simulation_short_failed:booking_free", {}, "closed_now")).toBe(false);
  });

  it("a below-the-mark run and a failed safety check say she was tested and failed", async () => {
    shows({
      gates: [
        gate("simulation", {
          passed: false,
          items: ["simulation_below_mark:7/9", "simulation_safety_failed:unknown"],
        }),
      ],
    });
    const out = await draw(locale);
    // Each item is a sentence of its own; there is no line over them that says she was not tested.
    expect(m.Publish.gates.simulation).not.toHaveProperty("hint");
    expect(m.Publish.gates.simulation.items.simulation_below_mark).toContain("{passed}");
    expect(out).toContain(
      esc(
        m.Publish.gates.simulation.items.simulation_safety_failed.replace(
          "{scenario}",
          m.Publish.gates.simulation.scenarios.unknown,
        ),
      ),
    );
    expect(out).toContain(`href="${prefix}/businesses/${ID}/simulation?scenario=unknown"`);
  });

  it("a simulation item it does not know, or with a malformed number, is never shown raw", async () => {
    shows({
      gates: [
        gate("simulation", {
          passed: false,
          items: ["simulation_below_mark:x/y", "simulation_safety_failed:zz.new", "simulation_zz"],
        }),
      ],
    });
    const out = await draw(locale);
    expect(out.match(new RegExp(esc(m.Publish.gates.unknownItem), "g"))).toHaveLength(3);
    expect(out).not.toContain("simulation_zz");
  });

  it("a code it does not know is named as an item it does not know, never shown raw", async () => {
    shows({ gates: [gate("critical_facts", { passed: false, items: ["zz.newer_requirement"] })] });
    const out = await draw(locale);
    expect(out).toContain(esc(m.Publish.gates.unknownItem));
    expect(out).not.toContain("newer_requirement");
  });

  it.each(["administrator", "operator", "viewer"])(
    "%s reads all of it and has no publish or restore control",
    async (role) => {
      shows({}, role);
      const out = await draw(locale);
      expect(out).toContain(esc(m.Publish.gates.title));
      expect(out).toContain(esc(m.Publish.history.title));
      expect(out).toContain(esc(m.Publish.ownerOnly));
      expect(out).not.toContain('type="checkbox"');
      expect(out).not.toContain('type="submit"');
      expect(out).not.toContain("<dialog");
      expect(out).not.toContain(esc(m.Publish.history.restoreOf.split("{")[0]!));
    },
  );

  it("the owner's history: who published, which is live, a restore for every other version", async () => {
    const out = await draw(locale);
    const table = out.slice(out.lastIndexOf("<tbody>"), out.lastIndexOf("</tbody>"));
    expect([...table.matchAll(/<tr data-version="(\d+)"/g)].map((row) => row[1])).toEqual([
      "2",
      "1",
    ]);
    expect(table).toContain(esc(m.Publish.history.you));
    expect(table).toContain(esc(m.Publish.history.other));
    expect(table).toContain(esc(m.Publish.history.liveNow));
    expect(table).toContain(esc(m.Publish.history.replaced));
    // Only version 1 can be restored: version 2 is the live one.
    expect([...table.matchAll(/aria-label="([^"]*)"/g)].map((label) => label[1])).toEqual([
      esc(m.Publish.history.restoreOf.replace("{version}", "1")),
    ]);
    // Names and emails never reach the page.
    expect(out).not.toMatch(/published_by"|@/);
  });

  it("the restore asks first, and while it runs the dialog cannot be dismissed", async () => {
    const idle = await draw(locale);
    expect(idle).toContain("<dialog");
    expect(idle).not.toMatch(/<dialog[^>]*tabindex/);
    actions.pending = true;
    expect(await draw(locale)).toMatch(/<dialog[^>]*tabindex="-1"/);
  });

  it.each([
    [{ status: "restored", version: 1 }, "status", "restored"],
    [{ status: "already", version: 1 }, "status", "already"],
    [{ status: "gone" }, "alert", "gone"],
    [{ status: "forbidden" }, "alert", "forbidden"],
    [{ status: "unavailable" }, "alert", "unavailable"],
    [{ status: "error" }, "alert", "error"],
  ] as const)("after the restore answers %j, the history says so", async (state, role, key) => {
    actions.rollback = state;
    shows(liveIs(1));
    const out = await draw(locale);
    const text = (m.Publish.history[key] as string).replace("{version}", "1");
    expect(out).toMatch(new RegExp(`<p[^>]*role="${role}"[^>]*>${esc(text)}</p>`));
  });

  it.each([
    [
      { status: "published", version: 3 },
      "status",
      m.Publish.result.done.replace("{version}", "3"),
    ],
    [
      { status: "unchanged", version: 3 },
      "status",
      m.Publish.result.unchanged.replace("{version}", "3"),
    ],
    [{ status: "refused", refusal: { reason: "changed" } }, "alert", m.Publish.result.changed],
    [
      { status: "refused", refusal: { reason: "gates", gates: [] } },
      "alert",
      m.Publish.result.refused,
    ],
    [{ status: "forbidden" }, "alert", m.Publish.result.forbidden],
    [{ status: "unavailable" }, "alert", m.Publish.result.unavailable],
    [{ status: "error" }, "alert", m.Publish.result.error],
  ])(
    "after the publish answers %j the %s region says so, and the other is empty",
    async (state, role, text) => {
      actions.publish = state;
      // A refusal for the conditions comes with one that did not pass.
      const refused = "refusal" in state && state.refusal?.reason === "gates";
      const gates = [gate("handoff", { passed: false, items: ["handoff_off"] })];
      shows({ ...liveIs(3), ...(refused ? { gates } : {}) });
      const out = await draw(locale);
      const regions = [
        ...out.matchAll(
          /<(?:div|p) role="(alert|status)"[^>]*>(?:<svg aria-hidden="true".*?<\/svg>)?(.*?)<\//g,
        ),
      ]
        // The restore's own line is above; the publish form's two regions are the last two.
        .slice(-2)
        .map((region) => [region[1], region[2]]);
      expect(regions).toEqual(
        ["alert", "status"].map((name) => [name, name === role ? esc(text) : ""]),
      );
    },
  );

  // T345: what an action said is true only while the version it names is the live one.
  const done = (version: number) => m.Publish.result.done.replace("{version}", String(version));
  const restored = (version: number) =>
    m.Publish.history.restored.replace("{version}", String(version));

  it.each([
    ["published", m.Publish.result.done],
    ["unchanged", m.Publish.result.unchanged],
  ])(
    "'%s' goes once a restore made another version live, with its check mark",
    async (status, words) => {
      actions.publish = { status, version: 2 };
      shows(liveIs(2));
      const text = esc(words.replace("{version}", "2"));
      expect(await draw(locale)).toContain(text);
      actions.rollback = { status: "restored", version: 1 };
      shows(liveIs(1));
      const out = await draw(locale);
      expect(out).not.toContain(text);
      expect(out).toContain(esc(restored(1)));
      expect(out).toMatch(/<p role="status" class="[^"]*"><\/p><\/form>/);
    },
  );

  it.each(["restored", "already"] as const)(
    "'%s' goes once a later publish made another version live",
    async (status) => {
      actions.rollback = { status, version: 1 };
      actions.publish = { status: "published", version: 3 };
      shows(liveIs(3));
      const out = await draw(locale);
      expect(out).toContain(esc(done(3)));
      expect(out).not.toContain(esc(m.Publish.history[status].replace("{version}", "1")));
    },
  );

  it("a view that cannot be read is the page's error state with a retry, and no publish control", async () => {
    api.readPublishView.mockResolvedValue({ status: "error" });
    const out = await draw(locale);
    expect(out).toContain(`<h1 class="text-h1">${m.Publish.title}</h1>`);
    expect(out).toContain(esc(m.Publish.loadError));
    expect(out).toContain(`<a href="${prefix}/businesses/${ID}/publish"`);
    expect(out).not.toContain('type="submit"');
  });

  it("the Brain's own words in the table are text, not markup", async () => {
    shows({
      changes: {
        rows: [
          {
            kind: "changed",
            section: "services",
            item: "<img src=x>",
            field: "description",
            before: "<script>alert(1)</script>",
            after: "ok",
          },
        ],
      },
    });
    const out = await draw(locale);
    expect(out).not.toContain("<script>");
    expect(out).not.toContain("<img");
    expect(out).toContain("&lt;img src=x&gt;");
  });
});
