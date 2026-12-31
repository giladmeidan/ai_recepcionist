// The count before the tab's title (T360). The app has no DOM test environment, so the page and the observer are fakes:
// the observer's callback is what Next writing the title again would set off.
import { describe, expect, it } from "vitest";
import { holdTitlePrefix, titlePrefix } from "./tab-title";

function fake(title: string) {
  const page = { title, head: {} };
  const seen = { changed: () => {}, disconnected: false };
  class Observer {
    constructor(callback: () => void) {
      seen.changed = callback;
    }
    observe() {}
    disconnect() {
      seen.disconnected = true;
    }
  }
  const hold = (prefix: string) =>
    holdTitlePrefix(
      prefix,
      page as unknown as Document,
      Observer as unknown as typeof MutationObserver,
    );
  return { page, seen, hold };
}

describe("the count before the title", () => {
  it("is the number, or 99+", () => {
    expect(titlePrefix(3)).toBe("(3) ");
    expect(titlePrefix(100)).toBe("(99+) ");
  });

  it("is put before the page's title, again when Next writes the title, and taken off at the end", () => {
    const tab = fake("שיחות");
    const stop = tab.hold("(1) ");
    expect(tab.page.title).toBe("(1) שיחות");
    tab.seen.changed();
    expect(tab.page.title).toBe("(1) שיחות");
    tab.page.title = "יומן";
    tab.seen.changed();
    expect(tab.page.title).toBe("(1) יומן");
    stop();
    expect(tab.page.title).toBe("יומן");
    expect(tab.seen.disconnected).toBe(true);
  });

  it("leaves a page with no title alone, and takes off nothing that is not there", () => {
    const tab = fake("");
    const stop = tab.hold("(1) ");
    expect(tab.page.title).toBe("");
    tab.page.title = "(2024) דוח";
    stop();
    expect(tab.page.title).toBe("(2024) דוח");
  });
});
