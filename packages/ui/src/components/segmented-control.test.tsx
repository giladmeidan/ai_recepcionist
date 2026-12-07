import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { SegmentedControl } from "./segmented-control";

const OPTIONS = [
  { value: "password", label: "Password", icon: <svg /> },
  { value: "code", label: "Code" },
] as const;
const inputs = (html: string) => [...html.matchAll(/<input [^>]*>/g)].map((m) => m[0]);
const labels = (html: string) => [...html.matchAll(/<label [^>]*>/g)].map((m) => m[0]);

describe("SegmentedControl", () => {
  const html = renderToStaticMarkup(
    <SegmentedControl
      aria-label="Sign in with"
      name="way"
      options={OPTIONS}
      defaultValue="password"
    />,
  );

  it("is a named radiogroup of native radios that share a name; the default is checked without script", () => {
    expect(html).toMatch(
      /^<div role="radiogroup" data-slot="segmented-control" class="[^"]*" aria-label="Sign in with">/,
    );
    const [first, second] = inputs(html);
    for (const one of [first!, second!]) {
      expect(one).toContain('type="radio"');
      expect(one).toContain('name="way"');
    }
    expect(first).toContain('value="password"');
    expect(first).toContain('checked=""');
    expect(second).not.toContain("checked");
  });

  it("draws 44 px segments, the chosen one navy with white text and semibold (not colour alone)", () => {
    const segment = labels(html)[0]!;
    for (const part of [
      "min-h-11",
      "has-checked:bg-primary",
      "has-checked:text-primary-foreground",
      "has-checked:font-semibold",
      "has-disabled:opacity-50",
      "hover:text-foreground",
    ]) {
      expect(segment).toContain(part);
    }
  });

  it("lets each radio cover its segment with no look of its own, so the global focus outline rings the segment", () => {
    const radio = inputs(html)[0]!;
    expect(radio).toContain("absolute inset-0");
    expect(radio).toContain("appearance-none");
    expect(radio).not.toMatch(/sr-only|outline-(none|hidden)|(^|[\s"])ring/);
    expect(html).not.toMatch(/\b(?:left|right)-|\b[mp][lr]-/);
  });

  it("puts a decorative icon before the label, the label names the radio", () => {
    expect(html).toMatch(
      /<span aria-hidden="true" class="flex"><svg><\/svg><\/span>Password<\/label>/,
    );
  });

  it("can be controlled, and disabled as a whole or by choice", () => {
    const controlled = renderToStaticMarkup(
      <SegmentedControl
        aria-labelledby="l"
        name="way"
        options={[OPTIONS[0], { value: "code", label: "Code", disabled: true }]}
        value="code"
        onValueChange={() => {}}
        required
      />,
    );
    const [first, second] = inputs(controlled);
    expect(first).not.toContain("checked");
    expect(second).toContain('checked=""');
    expect(second).toContain('disabled=""');
    expect(first).toContain('required=""');
    const off = renderToStaticMarkup(
      <SegmentedControl aria-label="x" name="w" options={OPTIONS} disabled />,
    );
    expect(inputs(off).every((one) => one.includes('disabled=""'))).toBe(true);
  });

  it("needs a name for the group", () => {
    // @ts-expect-error a radiogroup is named by aria-label or aria-labelledby
    renderToStaticMarkup(<SegmentedControl name="w" options={OPTIONS} />);
  });
});
