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

// T209: a file that states its own date says it as a month and a year; what was read says the day.
describe.each([
  ["he", "תאריך המסמך: נובמבר 2026", "נקרא ב־1 בנובמבר 2026"],
  ["en", "Document date: November 2026", "Read on November 1, 2026"],
] as const)("the date of a source in %s", (locale, document, read) => {
  const draw = (kind: "document" | "read") =>
    html(
      locale,
      <SourceDetails
        found={found({
          source: "file",
          source_place: null,
          quote: null,
          source_date: "2026-11-01",
          source_date_kind: kind,
        })}
      />,
    );
  it("a document's is the month and the year, a read one's the day", () => {
    expect(draw("document")).toContain(document);
    expect(draw("read")).toContain(read);
  });
});

// T227: a suggestion the agent made from the owner's description has a fixed code for a name. It is worded, never shown.
describe.each(["he", "en"] as const)(
  "a suggestion from the owner's description in %s",
  (locale) => {
    const draw = (source: "interview" | "website", name: string | null) =>
      html(locale, <SourceName source={source} source_name={name} />);

    it("says it came from the description, and never the code", () => {
      const out = draw("interview", "owner_description");
      expect(out).toBe(catalogues[locale].Sources.description);
      expect(out).not.toContain("owner_description");
    });

    it("never shows the code of the fields the agent guessed as a place", () => {
      const out = html(
        locale,
        <SourceDetails
          found={found({
            source: "interview",
            source_name: "owner_description",
            source_place: "inferred:tone,greeting",
            source_date: null,
            source_date_kind: null,
          })}
        />,
      );
      expect(out).toContain("תספורת נשים 120 ש״ח");
      expect(out).not.toContain("inferred:");
    });

    it("is only an interview's: another source with that name is a name as before", () => {
      expect(draw("website", "owner_description")).toContain("<bdi>owner_description</bdi>");
      expect(draw("interview", null)).toBe(catalogues[locale].Sources.interview);
    });
  },
);
