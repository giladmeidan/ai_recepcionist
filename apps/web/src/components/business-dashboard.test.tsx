import { buttonVariants } from "@aibos/ui";
import { describe, expect, it } from "vitest";
import { catalogues, esc, html, ID, view } from "../test-support/businesses";
import type { OnboardingState } from "../setup/view";
import { BusinessDashboard, setupProgress } from "./business-dashboard";

// T218: the dashboard in the new look. The page tests (`[id]/dashboard.test.tsx`) cover loading and which
// action shows for which state and role; these cover what the component draws from what it is given.

describe("setupProgress: the step of the four the session is at, and the one after it", () => {
  it.each([
    ["created", 0, "sources"],
    ["sources", 1, "discovery"],
    ["discovery", 2, "review"],
    ["review", 3, "ready"],
    ["ready", 4, null],
  ] as const)("%s: step %i of 4, next %s", (state, step, next) => {
    expect(setupProgress(state as OnboardingState)).toEqual({ step, total: 4, next });
  });
});

describe.each(["he", "en"] as const)("BusinessDashboard in %s", (locale) => {
  const m = catalogues[locale];
  const prefix = locale === "he" ? "" : "/en";
  const draw = (props: Partial<Parameters<typeof BusinessDashboard>[0]> = {}) =>
    html(locale, <BusinessDashboard business={view()} {...props} />);
  const stepOf = (step: number, name: string) =>
    m.Setup.announce.step
      .replace("{step}", String(step))
      .replace("{total}", "4")
      .replace("{name}", name);
  const bar = (out: string) =>
    /<div class="[^"]*\bbg-brand\b[^"]*" style="width:([^"]*)"/.exec(out)?.[1];

  it.each([
    ["sources", 1, "25%", m.Setup.steps.sources, m.Setup.steps.discovery],
    ["discovery", 2, "50%", m.Setup.steps.discovery, m.Setup.steps.review],
    ["review", 3, "75%", m.Setup.steps.review, m.Setup.steps.ready],
    ["ready", 4, "100%", m.Setup.steps.ready, null],
  ] as const)(
    "%s: the step with its name, the bar and the next step",
    (state, step, width, name, next) => {
      const out = draw({ setup: state });
      expect(out).toContain(esc(stepOf(step, name)));
      expect(bar(out)).toBe(width);
      // The bar is drawn for the eye; the line above it says the same in words.
      expect(out).toMatch(/<div aria-hidden="true" class="[^"]*\bbg-muted\b/);
      if (next === null) expect(out).not.toContain(esc(m.Dashboard.setupNext.split("{")[0]!));
      else expect(out).toContain(esc(m.Dashboard.setupNext.replace("{name}", next)));
    },
  );

  // T218 review (code #5, UX #6): published at READY is a finished setup, not "ready to publish".
  it("ready and published: the setup is complete, with a full bar and no step line", () => {
    const out = draw({ setup: "ready", published: true, percent: 100 });
    expect(out).toContain(`>${esc(m.Dashboard.setupDone)}</span>`);
    expect(bar(out)).toBe("100%");
    expect(out).not.toContain(esc(stepOf(4, m.Setup.steps.ready)));
    expect(out).not.toContain(esc(m.Dashboard.setupNext.split("{")[0]!));
  });

  // T307: "complete" is for a Brain that is, not for a version that was published once.
  it.each([72, null] as const)(
    "ready and published with the Brain at %s%%: never says the setup is complete",
    (percent) => {
      const out = draw({ setup: "ready", published: true, percent });
      expect(out).not.toContain(esc(m.Dashboard.setupDone));
      if (percent === null) expect(out).not.toContain(esc(m.Dashboard.brainPercent.split("{")[0]!));
      else expect(out).toContain(esc(m.Dashboard.brainPercent.replace("{percent}", "72")));
    },
  );

  it.each([false, null] as const)(
    "ready, published %s: still step 4 of 4, not complete",
    (published) => {
      const out = draw({ setup: "ready", published });
      expect(out).toContain(esc(stepOf(4, m.Setup.steps.ready)));
      expect(out).not.toContain(esc(m.Dashboard.setupDone));
    },
  );

  it("created: not started, an empty bar, the first step next", () => {
    const out = draw({ setup: "created" });
    expect(out).toContain(esc(m.Dashboard.setupNotStarted));
    expect(bar(out)).toBe("0%");
    expect(out).toContain(esc(m.Dashboard.setupNext.replace("{name}", m.Setup.steps.sources)));
  });

  it("no session state: no progress and no setup action", () => {
    const out = draw({ setup: null });
    expect(bar(out)).toBeUndefined();
    expect(out).not.toContain(`class="${esc(buttonVariants())}"`);
  });

  // T218 review (UX #3): beside the 232 px sidebar the card is stacked until `lg`, then text and action side by side.
  it("the setup card is stacked until lg", () => {
    const card = /<section aria-labelledby="[^"]+"[^>]*><div data-slot="card" class="([^"]*)"/
      .exec(draw({ setup: "discovery" }))![1]!
      .split(" ");
    expect(card).toEqual(expect.arrayContaining(["flex-col", "lg:flex-row"]));
    expect(card.filter((c) => c.startsWith("sm:") || c.startsWith("md:"))).toEqual([]);
  });

  it("the setup action is the one primary button, to the setup agent", () => {
    const out = draw({ setup: "discovery" });
    const primary = [...out.matchAll(/<a [^>]*>/g)].filter((a) =>
      a[0].includes(`class="${esc(buttonVariants())}"`),
    );
    expect(primary).toHaveLength(1);
    expect(primary[0]![0]).toContain(`href="${prefix}/businesses/${ID}/setup"`);
    expect(out).toContain(`>${esc(m.Dashboard.setupLink)}</a>`);
  });

  it.each(["viewer", "operator"] as const)("a %s sees the progress but no setup action", (role) => {
    const out = html(
      locale,
      <BusinessDashboard business={view({ role })} setup="discovery" published={false} />,
    );
    expect(out).toContain(esc(stepOf(2, m.Setup.steps.discovery)));
    expect(out).not.toContain(esc(m.Dashboard.setupLink));
    expect(out).not.toContain(`class="${esc(buttonVariants())}"`);
  });

  it.each([
    [true, "published", 'data-tone="success"'],
    [false, "notPublished", 'data-tone="neutral"'],
  ] as const)("published %s: the badge says so", (published, key, tone) => {
    const out = draw({ setup: "ready", published });
    const badge = /<span data-slot="badge"[^>]*>(.*?)<\/span>/.exec(out);
    expect(badge?.[0]).toContain(tone);
    expect(badge?.[1]).toContain(esc(m.Dashboard[key]));
  });

  it("published not known: no badge", () => {
    expect(draw({ setup: "ready", published: null })).not.toContain('data-slot="badge"');
  });

  it("the facts are a definition list on a card under their own heading", () => {
    const out = draw();
    const card =
      /<section aria-labelledby="([^"]+)"[^>]*><div data-slot="card"[^>]*><h2 id="([^"]+)"[^>]*>([^<]*)<\/h2><dl/.exec(
        out,
      );
    expect(card?.[1]).toBe(card?.[2]);
    expect(card?.[3]).toBe(esc(m.Dashboard.factsTitle));
  });

  it("links to the setup agent, the Business Brain, the receptionist's settings and the playground, each with its line", () => {
    const out = draw();
    const links = [...out.matchAll(/<a href="([^"]*)"[^>]*>(.*?)<\/a>/g)].map((a) => ({
      href: a[1],
      text: a[2]!,
    }));
    const rows = [
      ["/setup", m.Sidebar.setup, m.Dashboard.links.setup],
      ["/details", m.Sidebar.details, m.Dashboard.links.details],
      ["/receptionist", m.Sidebar.receptionist, m.Dashboard.links.receptionist],
      ["/playground", m.Sidebar.playground, m.Dashboard.links.playground],
      ["/simulation", m.Sidebar.simulation, m.Dashboard.links.simulation],
    ];
    for (const [path, name, line] of rows) {
      const row = links.filter((link) => link.href === `${prefix}/businesses/${ID}${path}`);
      expect(row, path).toHaveLength(1);
      expect(row[0]!.text).toContain(`>${esc(name!)}</span>`);
      expect(row[0]!.text).toContain(`>${esc(line!)}</span>`);
      // The chevron points along the line, so it mirrors in Hebrew.
      expect(row[0]!.text).toContain("rtl:-scale-x-100");
    }
  });
});
