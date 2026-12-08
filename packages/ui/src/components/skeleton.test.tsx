import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Skeleton } from "./skeleton";

describe("Skeleton", () => {
  it("is a muted shape that pulses only when motion is allowed, hidden from assistive technology", () => {
    const html = renderToStaticMarkup(<Skeleton className="h-4 w-32" />);
    expect(html).toBe(
      '<div data-slot="skeleton" aria-hidden="true" class="rounded-md bg-muted motion-safe:animate-pulse h-4 w-32"></div>',
    );
  });
});
