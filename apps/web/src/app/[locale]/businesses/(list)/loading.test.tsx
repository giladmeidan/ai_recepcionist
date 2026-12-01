import { describe, expect, it } from "vitest";
import { catalogues, html } from "../../../../test-support/businesses";
import Loading from "./loading";

describe("businesses loading state", () => {
  it.each(["he", "en"] as const)("shows Loading.label with role=status in %s", (locale) => {
    expect(html(locale, <Loading />)).toContain(
      `<p role="status" class="text-muted-foreground">${catalogues[locale].Loading.label}</p>`,
    );
  });
});
