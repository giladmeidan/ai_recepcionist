import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AuthCard } from "./auth-card";

// The sign-in and sign-up card is the shared `Card` with its own layout classes (A2 compares the
// computed styles in a browser; this pins the classes that produce them, so a change that drops one
// fails here without a browser).
describe("AuthCard", () => {
  const html = renderToStaticMarkup(<AuthCard>inside</AuthCard>);
  const classes = /class="([^"]*)"/.exec(html)![1]!.split(" ");

  it("is a Card with the children inside", () => {
    expect(html).toMatch(/^<div data-slot="card" /);
    expect(html).toContain(">inside</div>");
  });

  it("keeps the card's own look: radius, border, fill, phone padding", () => {
    for (const name of ["rounded-xl", "border", "border-border", "bg-card", "p-5"]) {
      expect(classes).toContain(name);
    }
  });

  it("keeps the layout: centred, full width up to 440 px, 32 px padding from sm", () => {
    for (const name of ["mx-auto", "w-full", "max-w-110", "sm:p-8"]) {
      expect(classes).toContain(name);
    }
  });
});
