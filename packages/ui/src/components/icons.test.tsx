import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  ChatIcon,
  ChevronDownIcon,
  ChevronForwardIcon,
  EnvelopeIcon,
  EyeIcon,
  EyeOffIcon,
  FlaskIcon,
  GlobeIcon,
  LockIcon,
  StrokeIcon,
} from "./icons";

// T221 item 5: the stroke icons two or more screens draw live here, once, in the kit's one style.
const SHARED = {
  ChatIcon,
  ChevronDownIcon,
  ChevronForwardIcon,
  EnvelopeIcon,
  EyeIcon,
  EyeOffIcon,
  FlaskIcon,
  GlobeIcon,
  LockIcon,
};

const classesOf = (html: string) => /class="([^"]*)"/.exec(html)![1]!.split(" ");

describe("the kit's stroke icons", () => {
  it.each(Object.entries(SHARED))(
    "%s is decorative, on the 16 px grid, a 1.5 px round stroke in the text colour, 16 px unless told",
    (_name, Icon) => {
      const html = renderToStaticMarkup(<Icon />);
      expect(html).toMatch(/^<svg aria-hidden="true" viewBox="0 0 16 16" fill="none"/);
      expect(html).toContain('stroke="currentColor"');
      expect(html).toContain('stroke-width="1.5"');
      expect(html).toContain('stroke-linecap="round"');
      expect(classesOf(html)).toContain("size-4");
      expect(classesOf(renderToStaticMarkup(<Icon className="size-3.5 shrink-0" />))).toEqual([
        "size-3.5",
        "shrink-0",
        ...(Icon === ChevronForwardIcon ? ["rtl:-scale-x-100"] : []),
      ]);
    },
  );

  // Design system, section 10: an icon that points along the line mirrors in RTL; one that does not, never.
  it("mirrors only the forward chevron in right-to-left pages", () => {
    for (const [name, Icon] of Object.entries(SHARED)) {
      const mirrored = renderToStaticMarkup(<Icon />).includes("rtl:-scale-x-100");
      expect([name, mirrored]).toEqual([name, Icon === ChevronForwardIcon]);
    }
  });

  it("gives a screen's own icon the same frame with StrokeIcon", () => {
    const html = renderToStaticMarkup(
      <StrokeIcon className="shrink-0">
        <path d="M1 1h2" />
      </StrokeIcon>,
    );
    expect(html).toBe(
      '<svg aria-hidden="true" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" class="size-4 shrink-0"><path d="M1 1h2"></path></svg>',
    );
  });
});
