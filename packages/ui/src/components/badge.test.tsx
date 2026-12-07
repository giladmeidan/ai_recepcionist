import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Badge, StatusPill } from "./badge";

const classes = (html: string) => /class="([^"]*)"/.exec(html)![1]!.split(" ");

describe("Badge", () => {
  it("is 22 px, 12 px text at weight 500, 6 px corners, neutral by default", () => {
    const html = renderToStaticMarkup(<Badge>Draft</Badge>);
    expect(html).toMatch(/^<span data-slot="badge" data-tone="neutral" /);
    expect(classes(html)).toEqual(
      expect.arrayContaining([
        "h-5.5",
        "text-caption",
        "font-medium",
        "rounded-md",
        "whitespace-nowrap",
        "bg-muted",
        "text-muted-foreground",
      ]),
    );
    expect(html).toMatch(/>Draft<\/span>$/);
  });

  it.each([
    ["brand", "bg-accent", "text-accent-foreground"],
    ["success", "bg-success-soft", "text-success"],
    ["warning", "bg-warning-soft", "text-warning"],
    ["danger", "bg-destructive-soft", "text-destructive"],
  ] as const)("%s is its text colour on its soft fill", (tone, fill, text) => {
    const found = classes(renderToStaticMarkup(<Badge tone={tone}>x</Badge>));
    expect(found).toContain(fill);
    expect(found).toContain(text);
  });

  it("can carry a check mark (success is cobalt, so the mark tells it from brand) or another icon", () => {
    const html = renderToStaticMarkup(
      <Badge tone="success" check>
        Live
      </Badge>,
    );
    expect(html).toMatch(/<svg aria-hidden="true"[^>]*>.*<\/svg>Live<\/span>$/);
    expect(renderToStaticMarkup(<Badge icon={<i />}>x</Badge>)).toContain("<i></i>x");
    expect(renderToStaticMarkup(<Badge>x</Badge>)).not.toContain("<svg");
  });

  it("takes a class (a round count) and has no text of its own", () => {
    const html = renderToStaticMarkup(<Badge className="rounded-full" />);
    expect(classes(html)).toContain("rounded-full");
    expect(classes(html)).not.toContain("rounded-md");
    expect(html.replace(/<[^>]+>/g, "")).toBe("");
  });

  it("is StatusPill by another name", () => {
    expect(StatusPill).toBe(Badge);
  });
});
