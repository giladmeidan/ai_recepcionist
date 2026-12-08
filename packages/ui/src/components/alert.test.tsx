import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Alert } from "./alert";

const classes = (html: string) => /class="([^"]*)"/.exec(html)![1]!.split(" ");

describe("Alert", () => {
  it("is a 12 px box with an icon at the start, the title and the body; info by default, no role of its own", () => {
    const html = renderToStaticMarkup(<Alert title="Heads up">Body</Alert>);
    expect(html).toMatch(/^<div data-slot="alert" data-tone="info" class="/);
    expect(html).not.toContain("role=");
    expect(classes(html)).toEqual(
      expect.arrayContaining([
        "rounded-xl",
        "border",
        "border-accent-border",
        "bg-accent-faint",
        "gap-3",
      ]),
    );
    expect(html.indexOf("<svg")).toBeLessThan(html.indexOf("Heads up"));
    expect(html).toContain(
      '<span aria-hidden="true" class="mt-0.75 shrink-0 [&amp;_svg]:size-4 text-brand">',
    );
    expect(html).toContain(
      '<div class="font-semibold text-foreground">Heads up</div><div class="mt-1">Body</div>',
    );
  });

  it.each([
    ["success", "bg-accent", "text-success"],
    ["warning", "bg-warning-soft", "text-warning"],
    ["danger", "bg-destructive-soft", "text-destructive"],
  ] as const)(
    "%s has its soft fill and its colour on the icon and the title",
    (tone, fill, colour) => {
      const html = renderToStaticMarkup(
        <Alert tone={tone} title="T">
          B
        </Alert>,
      );
      expect(classes(html)).toContain(fill);
      expect(html).toContain(`size-4 ${colour}"`);
      expect(html).toContain(`<div class="font-semibold ${colour}">T</div>`);
      expect(html).not.toMatch(/text-primary-foreground|(^|\s)bg-(destructive|warning)(\s|")/);
    },
  );

  it("passes the role the caller chooses", () => {
    expect(renderToStaticMarkup(<Alert role="alert">x</Alert>)).toContain('role="alert"');
    expect(renderToStaticMarkup(<Alert role="status">x</Alert>)).toContain('role="status"');
  });

  it("puts actions at the end (under the text on a phone) and lets the icon be replaced or dropped", () => {
    const html = renderToStaticMarkup(
      <Alert actions={<button type="button">Do</button>} icon={null}>
        x
      </Alert>,
    );
    expect(html).not.toContain("<svg");
    expect(html).toContain(
      '<div class="flex shrink-0 flex-wrap gap-2"><button type="button">Do</button></div>',
    );
    expect(html).toContain("flex-col gap-3 sm:flex-row");
    expect(renderToStaticMarkup(<Alert icon={<i />}>x</Alert>)).toContain("<i></i>");
  });

  it("body only: no title line, no gap above the body; no text of its own", () => {
    expect(renderToStaticMarkup(<Alert>x</Alert>)).toContain(
      '<div class="min-w-0 flex-1"><div>x</div></div>',
    );
    expect(renderToStaticMarkup(<Alert />).replace(/<[^>]+>/g, "")).toBe("");
  });
});
