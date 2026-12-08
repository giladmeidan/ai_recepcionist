import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { StatusPill } from "./status-pill";

// T220: the screens' pill is the kit's `Badge`, each tone onto the kit's; approved is the cobalt success with its
// check mark (no green, and not told from the brand badge by colour alone).
describe("StatusPill", () => {
  it.each([
    ["approved", "success", true],
    ["neutral", "neutral", false],
    ["warning", "warning", false],
    ["danger", "danger", false],
  ] as const)("%s is the kit's %s badge", (tone, kit, check) => {
    const out = renderToStaticMarkup(<StatusPill tone={tone}>words</StatusPill>);
    expect(out).toMatch(new RegExp(`^<span data-slot="badge" data-tone="${kit}"`));
    expect(out.includes("<svg")).toBe(check);
    expect(out).toMatch(/>words<\/span>$/);
  });
});
