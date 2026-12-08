// "Continue with Google" (T215): the markup of the button and its divider in both languages, the
// pending state that stops a second flow, and the notice a refused start leaves. Same stand-ins as
// the other form tests: the app has no DOM test environment, so the hooks are replaced.
import { readFileSync } from "node:fs";
import path from "node:path";
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import type { GoogleStartState } from "../auth/google";

const dom = vi.hoisted(() => ({
  state: undefined as unknown,
  pending: false,
  effects: [] as (() => unknown)[],
  dismissed: false,
}));

vi.mock("react", async (original) => {
  const actual = await original<typeof import("react")>();
  return {
    ...actual,
    useActionState: () => [dom.state, "GOOGLE-ACTION"],
    useEffect: (effect: () => unknown) => void dom.effects.push(effect),
    useState: (initial: unknown) => [dom.dismissed || initial, () => {}],
  };
});
vi.mock("react-dom", async (original) => ({
  ...(await original<typeof import("react-dom")>()),
  useFormStatus: () => ({ pending: dom.pending }),
}));
vi.mock("../auth/google-actions", () => ({ startGoogleAction: vi.fn() }));

import { GoogleButton } from "./google-button";
import { GoogleNotice } from "./google-notice";

const catalogues = { he, en } as const;
const START: GoogleStartState = { error: null };

function render(element: React.ReactNode, locale: "he" | "en") {
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={catalogues[locale]} timeZone="Asia/Jerusalem">
      {element}
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  dom.state = START;
  dom.pending = false;
  dom.effects.length = 0;
  dom.dismissed = false;
});

describe("GoogleButton", () => {
  it.each(["he", "en"] as const)(
    "%s: a form with the locale and next, the mark as a file, the words and the divider",
    (locale) => {
      const m = catalogues[locale].Google;
      const html = render(<GoogleButton locale={locale} next="/a/b" />, locale);
      expect(html).toContain(`name="locale" value="${locale}"`);
      expect(html).toContain('name="next" value="/a/b"');
      expect(html).toMatch(/<img src="\/google-g\.svg" alt="" width="20" height="20"/);
      expect(html).toContain(`>${m.button}<`);
      expect(html).toContain(`>${m.or}<`);
      expect(html).not.toContain('role="separator"');
      expect(html).toContain('type="submit"');
    },
  );

  it("the divider is visual only: a screen reader skips it", () => {
    const html = render(<GoogleButton locale="en" next="/" />, "en");
    expect(html).toMatch(/<div[^>]*aria-hidden="true"[^>]*><span[^>]*><\/span><span>or<\/span>/);
  });

  it("the outline is the visible grey token, not the faint border, with a 10 px gap", () => {
    const html = render(<GoogleButton locale="en" next="/" />, "en");
    const classes = /<button[^>]*class="([^"]*)"/.exec(html)![1]!.split(" ");
    expect(classes).toContain("border-muted-foreground");
    expect(classes).not.toContain("border-border");
    expect(classes).toContain("gap-2.5");
    expect(classes).not.toContain("gap-2");
  });

  it("the mark is a file that exists, a real SVG", () => {
    const svg = readFileSync(path.resolve(__dirname, "../../public/google-g.svg"), "utf8");
    expect(svg).toMatch(/^<svg[^>]*viewBox="10 10 20 20"/);
  });

  it("names the button by its text only: the mark is decoration", () => {
    const html = render(<GoogleButton locale="en" next="/" />, "en");
    expect(html).toContain('aria-hidden="true"');
    expect(html).not.toContain("aria-label");
  });

  it("is enabled when idle", () => {
    expect(render(<GoogleButton locale="en" next="/" />, "en")).not.toMatch(
      /<button[^>]*\sdisabled=""/,
    );
  });

  it.each(["he", "en"] as const)(
    "%s: while the action runs the button is disabled (no second flow) and shows the pending text",
    (locale) => {
      dom.pending = true;
      const m = catalogues[locale].Google;
      const html = render(<GoogleButton locale={locale} next="/" />, locale);
      expect(html).toMatch(/<button[^>]*\sdisabled=""/);
      // The pending text is the visible one, the label is the laid-over invisible one.
      expect(html).toMatch(new RegExp(`class="invisible[^"]*">${m.button}<`));
      expect(html).toContain(`>${m.pending}<`);
    },
  );

  it("keeps the pending text invisible when idle, so the button keeps one width", () => {
    const m = en.Google;
    const html = render(<GoogleButton locale="en" next="/" />, "en");
    expect(html).toMatch(new RegExp(`class="invisible[^"]*"[^>]*>${m.pending}<`));
  });

  it.each(["he", "en"] as const)(
    "%s: a refused start shows its notice in the alert region, and nothing before",
    (locale) => {
      const m = catalogues[locale].Google;
      const quiet = render(<GoogleButton locale={locale} next="/" />, locale);
      expect(quiet).toMatch(/<p data-slot="field-error"[^>]* role="alert"><\/p>/);
      dom.state = { error: "googleUnavailable" } satisfies GoogleStartState;
      const html = render(<GoogleButton locale={locale} next="/" />, locale);
      expect(html.replace(/&#x27;/g, "'")).toContain(`>${m.startUnavailable}<`);
    },
  );
});

describe("GoogleNotice", () => {
  it.each(["he", "en"] as const)("%s: the Google notice and the unavailable one", (locale) => {
    const m = catalogues[locale].Google;
    const text = (html: string) => html.replace(/&#x27;/g, "'");
    expect(text(render(<GoogleNotice notice="google" />, locale))).toContain(m.noticeGoogle);
    expect(text(render(<GoogleNotice notice="unavailable" />, locale))).toContain(
      m.noticeUnavailable,
    );
  });

  it("shows nothing for no notice, and nothing once dismissed", () => {
    expect(render(<GoogleNotice notice={null} />, "en")).toBe("");
    dom.dismissed = true;
    expect(render(<GoogleNotice notice="google" />, "en")).toBe("");
  });

  it("listens for the first submit anywhere on the page, before the forms see it, and cleans up", () => {
    const added = vi.fn();
    const removed = vi.fn();
    vi.stubGlobal("document", { addEventListener: added, removeEventListener: removed });
    render(<GoogleNotice notice="google" />, "en");
    const cleanup = dom.effects[0]!() as () => void;
    expect(added).toHaveBeenCalledWith("submit", expect.any(Function), {
      capture: true,
      once: true,
    });
    cleanup();
    expect(removed).toHaveBeenCalledWith("submit", added.mock.calls[0]![1], { capture: true });
    vi.unstubAllGlobals();
  });
});
