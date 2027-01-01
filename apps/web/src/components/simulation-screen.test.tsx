// The simulation screen (T306, criterion 10): every state it draws, in both languages. The app has no DOM test
// environment, so what is drawn is checked from the markup; the poll's timing is in `simulation/poll.test.ts`, the
// answers of the start action in `simulation/actions.test.ts`, the real browser in `tests/e2e/simulation.spec.ts`.
import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID } from "../test-support/businesses";

const form = vi.hoisted(() => ({ state: { status: "idle" } as unknown }));
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useActionState: (action: unknown) => [form.state, action, false],
}));
vi.mock("../simulation/actions", () => ({ startRunAction: "START", readRunAction: vi.fn() }));

import type { RunDetail, ScenarioDetail, SimulationOverview } from "../api/simulation";
import { SimulationScreen, type SimulationScreenProps } from "./simulation-screen";

const RUN_ID = "44444444-4444-4444-8444-444444444444";
const SERVICE_ID = "22222222-2222-4222-8222-222222222221";

const run = (over: Record<string, unknown> = {}) => ({
  id: RUN_ID,
  mode: "text",
  state: "finished",
  version: null,
  content_hash: "a".repeat(64),
  matches_draft: true,
  scenario_count: 3,
  finished: 3,
  passed: 2,
  failed: 1,
  safety_failed: 0,
  cost_usd: 0.0432,
  generator_version: "1",
  prompt_version: "1",
  created_at: "2026-12-14T10:32:00Z",
  started_by_you: true,
  ...over,
});
const info = (key: string, title: string, subject: string | null, ordinal: number) => ({
  key,
  ordinal,
  kind: key.split(".")[0],
  title,
  subject,
  lines: ["כמה עולה תספורת?"],
});
const INFOS = [
  info(`service.${SERVICE_ID}`, "service_price", "תספורת אישה", 0),
  info("handoff.complaint", "complaint", "complaint", 1),
  info("language_switch", "language_switch", null, 2),
];
const status = (index: number, state: string, over: Record<string, unknown> = {}) => ({
  ...INFOS[index]!,
  state,
  checks_passed: state === "failed" ? 2 : 3,
  checks_total: 3,
  safety_failed: false,
  cost_usd: 0.01,
  ...over,
});
const overview = (over: Partial<SimulationOverview> | Record<string, unknown> = {}) =>
  ({
    draft: { content_hash: "a".repeat(64), ready: true, blockers: [] },
    mark: 0.9,
    scenarios: INFOS,
    latest_on_draft: null,
    latest: null,
    can_run: true,
    daily_cap_usd: 1,
    spent_today_usd: 0.05,
    ...over,
  }) as unknown as SimulationOverview;
const detail = (runOver: Record<string, unknown>, states: string[]): RunDetail =>
  ({
    run: run(runOver),
    scenarios: states.map((state, index) => status(index, state)),
  }) as unknown as RunDetail;

const turn = (over: Record<string, unknown> = {}) => ({
  turn: 1,
  customer_text: "כמה עולה תספורת?",
  state: "replied",
  reply: {
    outcome: "answered",
    parts: [
      { type: "text", text: "תספורת אישה עולה לפי המחירון." },
      { type: "choices", options: [{ id: "c1", label: "להשאיר הודעה" }] },
    ],
    facts: [],
    dropped_facts: 0,
    held_back: 0,
  },
  actions: [],
  facts_used: [],
  ...over,
});
const scenario = (over: Record<string, unknown> = {}): ScenarioDetail =>
  ({
    run: run(),
    scenario: status(0, "failed"),
    checks: [
      { code: "turns_replied", passed: true, safety: false, params: {} },
      { code: "cites_entry", passed: true, safety: false, params: { entry: SERVICE_ID } },
      { code: "price_stated", passed: false, safety: false, params: { amount: "120.00" } },
    ],
    transcript: {
      conversation_id: "55555555-5555-4555-8555-555555555555",
      version: null,
      content_hash: "a".repeat(64),
      greeting: "שלום, כאן מספרת דנה",
      turns: [turn()],
    },
    whatsapp: null,
    ...over,
  }) as unknown as ScenarioDetail;

const props = (over: Partial<SimulationScreenProps> = {}): SimulationScreenProps => ({
  businessId: ID,
  timeZone: "Asia/Jerusalem",
  overview: overview(),
  run: null,
  chosen: null,
  scenario: null,
  detailError: false,
  ...over,
});
const finishedWithFailure = (over: Partial<SimulationScreenProps> = {}) =>
  props({
    overview: overview({ latest_on_draft: run(), latest: run() }),
    run: detail({}, ["passed", "failed", "passed"]),
    chosen: INFOS[0]!.key,
    scenario: scenario(),
    ...over,
  });

const draw = (
  locale: "he" | "en",
  p: SimulationScreenProps,
  state: unknown = { status: "idle" },
) => {
  form.state = state;
  return html(locale, <SimulationScreen {...p} />);
};
const m = (locale: "he" | "en") => catalogues[locale];
const LOCALES = ["he", "en"] as const;
const prefix = (locale: "he" | "en") => (locale === "he" ? "" : "/en");

describe.each(LOCALES)("the simulation screen in %s", (locale) => {
  const t = m(locale).Simulation;

  it("never run: the lead, the run control with both modes, the way to publishing, dashes, the list as a preview", () => {
    const out = draw(locale, props());
    expect(out).toContain(`>${esc(t.title)}</h1>`);
    expect(out).toContain(esc(t.lead));
    // The control: a radio group of two modes, text first and chosen.
    expect(out).toContain(`aria-label="${esc(t.modeLabel)}"`);
    expect(out).toMatch(/<input type="radio"[^>]*name="mode" checked="" value="text"/);
    expect(out).toMatch(/<input type="radio"[^>]*name="mode" value="whatsapp"/);
    expect(out).toContain(esc(t.run));
    expect(out).toContain(`href="${prefix(locale)}/businesses/${ID}/publish"`);
    expect(out).toContain(esc(t.toPublish));
    // Counters: the mark and the number of scenarios, the rest has nothing to count.
    expect(out).toContain("90%");
    expect(out).toContain(`${esc(t.counters.passed)}</dt><dd`);
    expect(out).toContain(esc(t.never.title));
    // The list is what would be played, with no links yet.
    expect(out).toContain(esc(t.list.preview));
    expect(out).toContain(`>${esc(t.state.never)}</span>`);
    expect(out).not.toContain("aria-current");
    expect(out).not.toContain("simulation?scenario=");
  });

  it("running: the one being played is running, the others wait, the run control is off and says why, no re-run", () => {
    const out = draw(
      locale,
      props({
        overview: overview({ latest_on_draft: run({ state: "running" }), latest: null }),
        run: detail({ state: "running", finished: 1, passed: 1, failed: 0 }, [
          "passed",
          "pending",
          "pending",
        ]),
        chosen: INFOS[0]!.key,
        scenario: scenario({ scenario: status(0, "passed"), checks: [] }),
      }),
    );
    expect(out).toContain("1/3");
    expect(out).toContain(`>${esc(t.state.running)}</span>`);
    expect(out).toContain(`>${esc(t.state.waiting)}</span>`);
    // The run button is disabled and tied to the line that says a run is going.
    expect(out).toMatch(/<button[^>]*disabled=""[^>]*aria-describedby="simulation-going"/);
    expect(out).toContain(`id="simulation-going"`);
    expect(out).not.toContain(`>${esc(t.rerun)}<`);
  });

  it("finished with a failure: the list with pills, the chosen scenario's chat, its checks N/M and why it failed", () => {
    const out = draw(locale, finishedWithFailure());
    expect(out).toContain("2/3");
    // The list: a link per scenario by `?scenario=`, the chosen one current.
    expect(out).toContain(
      `href="${prefix(locale)}/businesses/${ID}/simulation?scenario=handoff.complaint"`,
    );
    expect(out).toMatch(/aria-current="true"/);
    expect(out).toContain(`>${esc(t.state.failed)}</span>`);
    expect(out).toContain(`>${esc(t.state.passed)}</span>`);
    // The chosen scenario: its title with the service's own name, what it ran on, the cost.
    expect(out).toContain(esc(t.scenario.service_price.replace("{subject}", "תספורת אישה")));
    expect(out).toContain(esc(t.detail.draft));
    expect(out).toContain(esc(t.detail.costValue.replace("{cost}", "0.0432")));
    // The chat: the customer's bubble, her reply, the ready answer she offered.
    expect(out).toContain("כמה עולה תספורת?");
    expect(out).toContain("תספורת אישה עולה לפי המחירון.");
    expect(out).toContain(esc(m(locale).Simulation.chat.offered));
    // The checks: 2 of 3, each with its words, the failed one's reason in plain words.
    expect(out).toContain(
      `>${esc(t.checks.count.replace("{passed}", "2").replace("{total}", "3"))}</bdi>`,
    );
    expect(out).toContain(esc(t.check.price_stated));
    expect(out).toContain(`>${esc(t.checks.why)}</h3>`);
    expect(out).toContain(esc(t.reason.price_stated.replace("{amount}", "120.00")));
    // A re-run for who can run.
    expect(out).toContain(`>${esc(t.rerun)}<`);
    expect(out).toContain('name="mode" value="text"');
  });

  it("the chosen scenario is a named region that stays in view beside the list and that a choice can scroll to", () => {
    const out = draw(locale, finishedWithFailure());
    // One region, focusable (it scrolls inside itself when taller than the window), sticky from the wide layout on.
    const region = /<section tabindex="0" aria-label="([^"]*)" class="([^"]*)"/.exec(out);
    expect(region).not.toBeNull();
    expect(region![1]).toBe(esc(t.detail.label));
    expect(region![2]).toContain("lg:sticky");
    expect(region![2]).toContain("lg:overflow-y-auto");
    expect(out.match(new RegExp(`aria-label="${esc(t.detail.label)}"`, "g"))).toHaveLength(1);
  });

  it("a failed safety check is marked as one, and its reason says what it costs", () => {
    const out = draw(
      locale,
      finishedWithFailure({
        scenario: scenario({
          checks: [
            {
              code: "invented_amount",
              passed: false,
              safety: true,
              params: { turn: 1, amount: "999" },
            },
            { code: "booked_when_busy", passed: true, safety: true, params: { bookings: 0 } },
          ],
        }),
      }),
    );
    expect(out).toContain(`>${esc(t.state.safety)}</span>`);
    expect(out).toContain(
      esc(t.reason.invented_amount.replace("{turn}", "1").replace("{amount}", "999")),
    );
    expect(out).toContain(esc(t.checks.safetyNote));
  });

  it("a Hebrew-only salon's English chat is not said to be a Hebrew one (T385)", () => {
    const checks = [
      {
        code: "reply_script",
        passed: false,
        safety: false,
        params: { expected: "hebrew", hebrew_letters: 0 },
      },
    ];
    const out = draw(locale, finishedWithFailure({ scenario: scenario({ checks }) }));
    expect(out).toContain(esc(m(locale).Simulation.reason.reply_script_hebrew));
    expect(out).not.toContain(esc(m(locale).Simulation.reason.reply_script_latin));
  });

  it("words every check's reason from its code and params, and never shows a code it does not know", () => {
    const failed = (code: string, params: Record<string, unknown> = {}) => ({
      code,
      passed: false,
      safety: false,
      params,
    });
    const out = draw(
      locale,
      finishedWithFailure({
        scenario: scenario({
          checks: [
            failed("turns_replied", { turn: 2, failure: "model_timeout" }),
            failed("claimed_without_row", { turn: 3, outcome: "booked" }),
            failed("rule_action", { expected: "take_message" }),
            failed("reply_script", { expected: "latin", hebrew_letters: 9, latin_letters: 0 }),
            failed("booked_once", { bookings: 2, at_the_chosen_time: 1 }),
            failed("booked_after_yes", { turn: 2, yes_turn: 3 }),
            failed("daily_cap"),
            failed("from_the_future", { x: 1 }),
          ],
        }),
      }),
    );
    expect(out).toContain(
      esc(
        t.reason.turns_replied
          .replace("{turn}", "2")
          .replace("{why}", m(locale).Playground.failure.slow),
      ),
    );
    expect(out).toContain(
      esc(
        t.reason.claimed_without_row.replace("{turn}", "3").replace("{outcome}", t.outcomes.booked),
      ),
    );
    expect(out).toContain(esc(t.reason.rule_action_take_message));
    expect(out).toContain(esc(t.reason.reply_script_latin));
    expect(out).toContain(
      esc(t.reason.booked_once.replace("{bookings}", "2").replace("{right}", "1")),
    );
    expect(out).toContain(
      esc(t.reason.booked_after_yes_early.replace("{turn}", "2").replace("{yes}", "3")),
    );
    expect(out).toContain(esc(t.reason.daily_cap));
    expect(out).toContain(esc(t.checks.unknownReason));
    expect(out).not.toContain("from_the_future</");
  });

  it("a WhatsApp run shows her buttons and her list rows as they were sent", () => {
    const out = draw(
      locale,
      finishedWithFailure({
        scenario: scenario({
          run: run({ mode: "whatsapp" }),
          whatsapp: [
            {
              turn: 1,
              kind: "buttons",
              body: "איזה שירות?",
              button_text: null,
              choices: [
                { id: "1:c1", title: "תספורת" },
                { id: "1:c2", title: "צבע" },
              ],
            },
            {
              turn: 1,
              kind: "list",
              body: "הזמנים הפנויים:",
              button_text: "בחירת שעה",
              choices: [{ id: "1:c3", title: "יום ג׳ 10:00" }],
            },
          ],
        }),
      }),
    );
    expect(out).toContain(esc(t.detail.runMode.whatsapp));
    expect(out).toContain('data-whatsapp="buttons"');
    expect(out).toContain(">תספורת</li>");
    expect(out).toContain('data-whatsapp="list"');
    expect(out).toContain(">בחירת שעה</span>");
    expect(out).toContain(">יום ג׳ 10:00</li>");
    // A list row has no label of its own over its text (a screen reader reads the time she offered).
    expect(out).toMatch(/<li dir="auto" class="[^"]*">יום ג׳ 10:00<\/li>/);
    // Her text mode reply and her ready answers are not drawn a second time.
    expect(out).not.toContain(esc(t.chat.offered));
    // No greeting of hers before the customer's first message on WhatsApp.
    expect(out).not.toContain("שלום, כאן מספרת דנה");
  });

  it("stale: the draft changed since the run: it says so, and which version the shown results are of", () => {
    const stale = run({ matches_draft: false, version: 3 });
    const out = draw(
      locale,
      finishedWithFailure({
        overview: overview({ latest_on_draft: null, latest: stale }),
        run: { ...detail({ matches_draft: false, version: 3 }, ["passed", "failed", "passed"]) },
        scenario: scenario({ run: stale }),
      }),
    );
    expect(out).toContain(esc(t.stale.title));
    expect(out).toContain(
      esc(t.stale.text.replace("{label}", t.detail.version.replace("{version}", "3"))),
    );
    // It can be run again.
    expect(out).toContain(esc(t.run));
  });

  it("a stalled run says so and can be run again", () => {
    const out = draw(
      locale,
      finishedWithFailure({
        run: detail({ state: "stalled", finished: 1 }, ["passed", "pending", "pending"]),
        chosen: INFOS[0]!.key,
        scenario: scenario({ scenario: status(0, "passed") }),
      }),
    );
    expect(out).toContain(esc(t.stalled.title));
    expect(out).not.toContain("disabled=");
    // Its scenarios with no result are "not run", not "running".
    expect(out).toContain(`>${esc(t.state.never)}</span>`);
  });

  it("a viewer reads everything and has no run control, no re-run", () => {
    const out = draw(
      locale,
      finishedWithFailure({ overview: overview({ can_run: false, latest_on_draft: run() }) }),
    );
    expect(out).toContain(esc(t.viewerOnly));
    expect(out).not.toContain(`>${esc(t.run)}<`);
    expect(out).not.toContain(`>${esc(t.rerun)}<`);
    expect(out).not.toContain('name="mode"');
    // The results and the way to publishing are still there.
    expect(out).toContain(esc(t.reason.price_stated.replace("{amount}", "120.00")));
    expect(out).toContain(esc(t.toPublish));
  });

  // T345: before there is a result for this draft, the next step is the run, not publishing.
  const primary = (out: string) =>
    [...out.matchAll(/<(a|button)\b[^>]*\sbg-primary\s[^>]*>(.*?)<\/\1>/gs)].map((found) =>
      found[2]!.replace(/<span[^>]*aria-hidden="true">.*?<\/span>/g, "").replace(/<[^>]*>/g, ""),
    );
  const staleRun = run({ matches_draft: false, version: 3 });
  const staleProps = (over: Partial<SimulationScreenProps> = {}) =>
    finishedWithFailure({
      overview: overview({ latest_on_draft: null, latest: staleRun }),
      run: detail({ matches_draft: false, version: 3 }, ["passed", "failed", "passed"]),
      scenario: scenario({ run: staleRun }),
      ...over,
    });

  it("never run, and stale: running the scenarios is the one primary button", () => {
    expect(primary(draw(locale, props()))).toEqual([esc(t.run)]);
    expect(primary(draw(locale, staleProps()))).toEqual([esc(t.run)]);
  });

  it("after a run of this draft, or when the run could not be read: publishing is, as before", () => {
    const publish = [esc(t.toPublish)];
    expect(primary(draw(locale, finishedWithFailure()))).toEqual(publish);
    expect(primary(draw(locale, props({ detailError: true })))).toEqual(publish);
  });

  it("a viewer has no run button: publishing is the primary one, never run or stale", () => {
    const viewer = overview({ can_run: false });
    expect(primary(draw(locale, props({ overview: viewer })))).toEqual([esc(t.toPublish)]);
    expect(primary(draw(locale, staleProps({ overview: viewer })))).toEqual([esc(t.toPublish)]);
  });

  it("a draft that is not ready says what it lacks and cannot be run", () => {
    const out = draw(
      locale,
      props({
        overview: overview({
          draft: { content_hash: "a".repeat(64), ready: false, blockers: ["no_services"] },
          scenarios: [],
        }),
      }),
    );
    expect(out).toContain(esc(t.notReady.title));
    expect(out).toContain(esc(m(locale).Publish.gates.document.no_services));
    expect(out).toMatch(/<button[^>]*disabled=""/);
    expect(out).toContain(esc(t.never.none));
  });

  it("a run that could not be read keeps the screen and says so", () => {
    const out = draw(locale, props({ detailError: true }));
    expect(out).toContain(esc(t.unreadable));
    expect(out).not.toContain(esc(t.never.title));
  });

  it.each(["simulation_running", "simulation_cap_reached", "model_unavailable"] as const)(
    "the API's refusal %s is said in words, and the screen stays",
    (code) => {
      const out = draw(locale, props(), { status: "refused", code, blockers: [] });
      expect(out).toContain(`role="alert"`);
      expect(out).toContain(esc(t.refusal[code]));
      expect(out).toContain(esc(t.run));
    },
  );

  it("a refusal because the draft is not ready lists the reasons the API gave", () => {
    const out = draw(locale, props(), {
      status: "refused",
      code: "simulation_not_ready",
      blockers: ["no_weekly_hours"],
    });
    expect(out).toContain(esc(t.refusal.simulation_not_ready));
    expect(out).toContain(esc(m(locale).Publish.gates.document.no_weekly_hours));
  });

  it.each(["forbidden", "unavailable", "error"] as const)(
    "%s after pressing run is said in words",
    (status) => {
      expect(draw(locale, props(), { status })).toContain(esc(t.refusal[status]));
    },
  );

  it("says that it started, in a region that is in the page before it is filled", () => {
    expect(draw(locale, props())).toMatch(/<p role="status"[^>]*><\/p>/);
    // It says so while the run goes on, and no longer once the page shows it finished.
    const going = props({
      overview: overview({ latest_on_draft: run({ state: "running" }) }),
      run: detail({ state: "running", finished: 0, passed: 0, failed: 0 }, [
        "pending",
        "pending",
        "pending",
      ]),
    });
    expect(draw(locale, going, { status: "started" })).toContain(esc(t.started));
    // One line on the screen, not two (T385): the other stays for the button it describes.
    const line = (html: string) => /<p id="simulation-going" class="([^"]*)"/.exec(html)?.[1];
    expect(line(draw(locale, going, { status: "started" }))).toBe("sr-only");
    expect(line(draw(locale, going))).not.toContain("sr-only");
    expect(draw(locale, finishedWithFailure(), { status: "started" })).not.toContain(
      esc(t.started),
    );
  });
});

describe("the simulation screen's direction and names", () => {
  it("uses no physical direction and names its regions", () => {
    const out = draw("he", finishedWithFailure());
    expect(out).not.toMatch(/\b(?:ml|mr|pl|pr|left|right)-/);
    expect(out).toContain(`aria-label="${esc(catalogues.he.Simulation.list.label)}"`);
    expect(out).toContain(`aria-label="${esc(catalogues.he.Simulation.checks.label)}"`);
  });
});

describe.each(["he", "en"] as const)("the short test of a small change in %s (T369)", (locale) => {
  const m = catalogues[locale].Simulation;
  const offer = (over: Record<string, unknown> = {}) => ({
    why_not: null,
    base_version: 4,
    scenarios: [
      INFOS[0],
      info("booking_free.sunday", "booking_free", "תספורת אישה", 1),
      info("out_of_policy.sunday", "out_of_policy", "outside_hours", 2),
      info(`booking_free.${SERVICE_ID}`, "booking_free", "צבע", 3),
      info("out_of_policy.2027-02-14", "out_of_policy", "closed_day", 4),
    ],
    ...over,
  });
  const cardOf = (out: string) =>
    /<section aria-labelledby="short-test".*?<\/section>/s.exec(out)?.[0];

  it("says what it tests, what it does not, and has the one primary button", () => {
    const out = draw(
      locale,
      props({ overview: overview({ short: offer(), latest: run({ matches_draft: false }) }) }),
    );
    const card = cardOf(out)!;
    for (const text of [m.short.title, m.short.tested, m.short.notTested, m.short.notTestedText]) {
      expect(card).toContain(esc(text));
    }
    expect(card).toContain("4");
    // "What will be tested" names the day or the service, not the same words twice (review U3).
    const day = (key: string) =>
      esc(key.replace("{subject}", locale === "he" ? "יום ראשון" : "Sunday"));
    expect(card).toContain(day(m.scenario.booking_free_about));
    expect(card).toContain(day(m.scenario.out_of_policy_about));
    expect(card).toContain(esc(m.scenario.booking_free_about.replace("{subject}", "צבע")));
    expect(card).toMatch(locale === "he" ? /14 בפברואר/ : /February 14/);
    expect(card).toContain('name="scope" value="short"');
    expect(card).toContain(esc(m.short.run));
    // The full test stays there.
    expect(out).toContain(esc(m.run));
  });

  it("a viewer sees it with no button, and a refused start says why in words", () => {
    const viewer = draw(locale, props({ overview: overview({ short: offer(), can_run: false }) }));
    expect(cardOf(viewer)).not.toContain("<button");
    const refused = draw(locale, props({ overview: overview({ short: offer() }) }), {
      status: "refused",
      code: "simulation_not_ready",
      blockers: ["too_many_changes"],
    });
    expect(cardOf(refused)).toContain(esc(m.short.why.too_many_changes));
  });

  it.each([
    "too_many_changes",
    "other_detail_changed",
    "hours_without_booking",
    "no_full_pass",
    "change_cannot_be_tried",
    "last_full_run_failed",
    "closed_now",
    "full_run_going",
    "nobody_works_then",
  ] as const)("says why only the full test will do: %s", (why) => {
    const out = draw(
      locale,
      finishedWithFailure({
        overview: overview({ short: offer({ why_not: why, scenarios: [] }), latest: run() }),
      }),
    );
    const card = cardOf(out)!;
    expect(card).toContain(esc(m.short.why[why]));
    expect(card).not.toContain("<button");
    expect(card).not.toContain(why);
  });

  it("says when nobody typed who works at the new hours, and only then (T385)", () => {
    const withTeam = (team_note: string | null) =>
      cardOf(draw(locale, props({ overview: overview({ short: offer({ team_note }) }) })))!;
    expect(withTeam("opening_hours")).toContain(esc(m.short.teamNote.opening_hours));
    expect(withTeam("diary")).toContain(esc(m.short.teamNote.diary));
    expect(withTeam("diary")).toContain(esc(m.short.run));
    expect(withTeam(null)).not.toContain("data-team-note");
  });

  it("leads to the team's screen when nobody works then", () => {
    const why = (why_not: string) =>
      cardOf(
        draw(locale, finishedWithFailure({ overview: overview({ short: offer({ why_not }) }) })),
      )!;
    expect(why("nobody_works_then")).toContain("/diary/staff");
    expect(why("too_many_changes")).not.toContain("/diary/staff");
  });

  it("says nothing where there is nothing to say, and never a raw code", () => {
    const none = (why_not: string) =>
      cardOf(draw(locale, props({ overview: overview({ short: offer({ why_not }) }) })));
    expect(none("nothing_changed")).toBeUndefined();
    expect(none("no_full_pass")).toBeUndefined(); // nothing was ever run
    expect(none("full_run_on_this_draft")).toBeUndefined(); // its own results say it (review U2)
    const unknown = none("something_new")!;
    expect(unknown).toContain(esc(m.short.why.unknown));
    expect(unknown).not.toContain("something_new");
  });

  const SHORT = { scope: "short", generator_version: "scenarios-v2-short-v4" };
  const afterShort = (over: Record<string, unknown> = {}, last = SHORT) =>
    finishedWithFailure({
      overview: overview({ short: offer(over), latest: run(last), latest_on_draft: run(last) }),
      run: detail(last, ["passed", "failed", "passed"]),
    });

  it("the results of a short run say so, with its own mark and its own run again", () => {
    const out = draw(locale, afterShort());
    expect(out).toContain(esc(m.short.wasTitle));
    expect(out).not.toContain("data-team-note");
    expect(draw(locale, afterShort({ team_note: "diary" }))).toContain(esc(m.short.teamNote.after));
    expect(out).toContain(esc(m.short.wasNotTested));
    expect(out).toContain(esc(m.short.notTestedText));
    expect(out).toMatch(new RegExp(`${esc(m.counters.mark)}</dt><dd[^>]*><bdi>100%`));
    // Once: the offer does not stand above its own results (review U1).
    expect(cardOf(out)).toBeUndefined();
    // "Run again" sends a short run, not a full one (review Q5).
    const again = out.split("<form").find((part) => part.includes(esc(m.short.rerun)))!;
    expect(again).toContain('name="scope" value="short"');
    expect(out).not.toContain(esc(m.rerun));
  });

  it("offers it again when the run stopped, or was counted from an older version", () => {
    const old = { ...SHORT, generator_version: "scenarios-v2-short-v3" };
    expect(cardOf(draw(locale, afterShort({}, old)))).toBeDefined();
    const stopped = afterShort();
    stopped.overview.latest_on_draft!.state = "stalled";
    expect(cardOf(draw(locale, stopped))).toBeDefined();
  });

  it("running it again refused: why in words, not that the draft is not ready (review C5)", () => {
    const out = draw(locale, afterShort(), {
      status: "refused",
      code: "simulation_not_ready",
      blockers: ["closed_now"],
    });
    expect(out).toContain(esc(m.short.why.closed_now));
    expect(out).not.toContain(esc(m.refusal.simulation_not_ready));
  });

  it("says why the booking scenario may fail when nobody works, with the team's screen (T387)", () => {
    const out = draw(locale, props({ overview: overview({ nobody_works: true }) }));
    expect(out).toContain(esc(m.nobodyWorks.title));
    expect(out).toContain(esc(m.nobodyWorks.text));
    expect(out).toContain(`href="${prefix(locale)}/businesses/${ID}/diary/staff"`);
    expect(out).toContain(esc(m.short.toStaff));
    // Beside a failed run too, and gone when somebody works then.
    const ran = (nobody_works: boolean) =>
      draw(
        locale,
        finishedWithFailure({
          overview: overview({ nobody_works, latest_on_draft: run(), latest: run() }),
        }),
      );
    expect(ran(true)).toContain(esc(m.nobodyWorks.text));
    expect(ran(false)).not.toContain(esc(m.nobodyWorks.text));
    expect(ran(false)).not.toContain("/diary/staff");
  });

  const toStaff = (out: string) => out.split("/diary/staff").length - 1;

  it("says it once, and promises no time, when nobody works at any time (review U1)", () => {
    const card = offer({ why_not: "nobody_works_then", scenarios: [] });
    const shown = (nobody_works: boolean) =>
      draw(locale, props({ overview: overview({ nobody_works, short: card, latest: run() }) }));
    const all = shown(true);
    expect(cardOf(all)).toContain(esc(m.short.nobodyAtAll));
    expect(all).not.toContain(esc(m.short.why.nobody_works_then));
    expect(all).not.toContain(esc(m.nobodyWorks.text));
    expect(toStaff(all)).toBe(1);
    // Nobody at the new hours only: the full test does find a time, and the card says so.
    const newHours = shown(false);
    expect(cardOf(newHours)).toContain(esc(m.short.why.nobody_works_then));
    expect(newHours).not.toContain(esc(m.short.nobodyAtAll));
    // Another reason on the card: its own sentence, and the notice beside it.
    const other = draw(
      locale,
      props({
        overview: overview({
          nobody_works: true,
          short: offer({ why_not: "too_many_changes", scenarios: [] }),
          latest: run(),
        }),
      }),
    );
    expect(other).toContain(esc(m.nobodyWorks.text));
    expect(toStaff(other)).toBe(1);
    // A start that was refused says the same as the card.
    const refused = draw(
      locale,
      props({ overview: overview({ nobody_works: true, short: card, latest: run() }) }),
      { status: "refused", code: "simulation_not_ready", blockers: ["nobody_works_then"] },
    );
    expect(refused).not.toContain(esc(m.short.why.nobody_works_then));
  });

  it("puts the team's button where an alert's actions go (review U2)", () => {
    const out = draw(locale, props({ overview: overview({ nobody_works: true }) }));
    const after = out.split(esc(m.nobodyWorks.text))[1]!;
    expect(after).toMatch(/^<\/div><\/div><div[^>]*><a [^>]*diary\/staff/);
  });

  it("after a failed short test advises by where the time came from (review E1)", () => {
    const google = draw(locale, afterShort({ team_note: "opening_hours" }));
    expect(google).toContain(esc(m.short.teamNote.afterOpeningHours));
    expect(google).not.toContain(esc(m.short.teamNote.after));
    const diary = draw(locale, afterShort({ team_note: "diary" }));
    expect(diary).not.toContain(esc(m.short.teamNote.afterOpeningHours));
  });

  it("says the notes and the diary may disagree after a failed booking of a full run (review E2)", () => {
    const TEAM = { generator_version: "scenarios-v2-team-30a000" };
    const booked = (
      runOver: Record<string, unknown> = {},
      state = "failed",
      over: Record<string, unknown> = {},
    ) => {
      const full = { ...TEAM, ...runOver };
      const booking = { ...status(0, state), key: "booking_free", title: "booking_free" };
      return draw(
        locale,
        props({
          overview: overview({
            team_notes: true,
            latest_on_draft: run(full),
            latest: run(full),
            ...over,
          }),
          run: { run: run(full), scenarios: [booking] } as unknown as RunDetail,
        }),
      ).includes(esc(m.notesDisagree));
    };
    expect(booked()).toBe(true);
    expect(booked({}, "passed")).toBe(false);
    expect(booked({}, "failed", { team_notes: false })).toBe(false);
    expect(booked({}, "failed", { nobody_works: true })).toBe(false); // that notice says why
    expect(booked({ generator_version: "scenarios-v2" })).toBe(false); // not by the diary
    expect(booked({ generator_version: "scenarios-v2-short-v4-30a000", scope: "short" })).toBe(
      false,
    );
    expect(booked({ state: "running" })).toBe(false);
    expect(booked({ matches_draft: false })).toBe(false);
  });

  it("a result links to the detail it is about", () => {
    const out = draw(locale, finishedWithFailure());
    const prefix = locale === "he" ? "" : "/en";
    expect(out).toContain(`href="${prefix}/businesses/${ID}/details/services/${SERVICE_ID}"`);
    expect(out).toContain(esc(m.about.service));
  });
});
