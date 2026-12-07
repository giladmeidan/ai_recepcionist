import { describe, expect, it } from "vitest";
import { catalogues, html } from "../test-support/businesses";
import { SourceDetails, SourceName, type Found } from "./source-line";

// T207, criterion 16: a website suggestion shows the host and the page's path as plain text in a direction of its own,
// and its quote; never a link.
const found = (over: Partial<Found> = {}): Found => ({
  source: "website",
  source_name: "dana-salon.example",
  source_place: "https://dana-salon.example/prices?ref=nav",
  quote: "תספורת נשים 120 ש״ח",
  source_date: "2026-12-07",
  source_date_kind: "read",
  ...over,
});

describe.each(["he", "en"] as const)("a suggestion from a website in %s", (locale) => {
  const draw = (over: Partial<Found> = {}) =>
    html(
      locale,
      <>
        <p>
          <SourceName source="website" source_name={found(over).source_name} />
        </p>
        <SourceDetails found={found(over)} />
      </>,
    );

  it("shows the host, the path and the quote, as text and not a link", () => {
    const out = draw();
    expect(out).toContain(`${catalogues[locale].Sources.website}`);
    expect(out).toContain("<bdi>dana-salon.example</bdi>");
    expect(out).toContain('<bdi dir="ltr">dana-salon.example/prices</bdi>');
    expect(out).toContain("תספורת נשים 120 ש״ח");
    expect(out).not.toContain("<a ");
    expect(out).not.toContain("https://");
    expect(out).not.toContain("ref=nav");
  });

  it("a page or a host with markup in it is text", () => {
    const out = draw({
      source_name: "<b>x</b>.example",
      source_place: "https://x.example/%3Cscript%3E",
      quote: "<img src=x onerror=alert(1)>",
    });
    expect(out).not.toContain("<script");
    expect(out).not.toContain("<img");
    expect(out).not.toContain("<b>x");
    expect(out).toContain("&lt;img");
    expect(out).toContain("&lt;b&gt;x&lt;/b&gt;.example");
  });
});
