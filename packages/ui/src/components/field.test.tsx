import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { FieldError, FieldHint } from "./field";

describe("FieldHint", () => {
  it("is a 13 px secondary line with the id a field points at", () => {
    const html = renderToStaticMarkup(<FieldHint id="h">Hint</FieldHint>);
    expect(html).toBe(
      '<p data-slot="field-hint" class="text-small text-muted-foreground" id="h">Hint</p>',
    );
  });
});

describe("FieldError", () => {
  it("is the danger colour with an icon at the start, the id and the role the caller gives", () => {
    const html = renderToStaticMarkup(
      <FieldError id="e" role="alert">
        Wrong
      </FieldError>,
    );
    expect(html).toMatch(
      /^<p data-slot="field-error" class="[^"]*\btext-destructive\b[^"]*" id="e" role="alert">/,
    );
    expect(html).toMatch(/<svg aria-hidden="true"[^>]*>.*<\/svg>Wrong<\/p>$/);
    expect(html).toContain("font-medium");
  });

  it("empty, it stays in the page with no icon and no room", () => {
    const html = renderToStaticMarkup(<FieldError id="e" role="alert" />);
    expect(html).not.toContain("<svg");
    expect(html).toContain("not-empty:mt-1.5");
    expect(html.replace(/<[^>]+>/g, "")).toBe("");
  });

  it("requires an id", () => {
    // @ts-expect-error an error line is pointed at by aria-describedby, so it needs an id
    renderToStaticMarkup(<FieldError>x</FieldError>);
  });
});
