import { describe, expect, it, vi } from "vitest";
import { catalogues, html } from "../test-support/businesses";
import { AllBusinessesLink } from "./all-businesses-link";

vi.mock("next/navigation", async (original) =>
  (await import("../test-support/navigation")).withNavigation(await original()),
);

describe.each(["he", "en"] as const)("AllBusinessesLink in %s", (locale) => {
  const out = html(locale, <AllBusinessesLink />);

  it("is a link to the businesses list with the sidebar's approved text, and nothing else", () => {
    const prefix = locale === "he" ? "" : "/en";
    expect(out).toMatch(
      new RegExp(
        `<a [^>]*href="${prefix}/businesses"[^>]*>${catalogues[locale].Sidebar.allBusinesses}</a>`,
      ),
    );
    expect(out.match(/<a\b/g)).toHaveLength(1);
    expect(out).not.toContain("<svg");
  });

  it("looks like the app's inline text link: emerald, underlined, with the invisible 44 px tap area", () => {
    const classes = /<a [^>]*class="([^"]*)"/.exec(out)![1]!.split(" ");
    expect(classes).toEqual(
      expect.arrayContaining([
        "text-primary",
        "underline",
        "underline-offset-4",
        "relative",
        "after:absolute",
      ]),
    );
  });
});
