import { describe, expect, it, vi } from "vitest";
import { revealOnPhone, WIDE } from "./reveal";

const panel = () => ({ scrollIntoView: vi.fn(), focus: vi.fn() });

describe("revealOnPhone", () => {
  it("scrolls the detail into view and focuses it on a narrow screen", () => {
    const shown = panel();
    const asked: string[] = [];
    const did = revealOnPhone(shown, (query) => (asked.push(query), { matches: false }));
    expect(did).toBe(true);
    expect(asked).toEqual([WIDE]);
    expect(shown.focus).toHaveBeenCalledWith({ preventScroll: true });
    expect(shown.scrollIntoView).toHaveBeenCalledWith({ block: "start", behavior: "smooth" });
  });

  it("does nothing beside the list on a wide screen, or with no detail drawn", () => {
    const shown = panel();
    expect(revealOnPhone(shown, () => ({ matches: true }))).toBe(false);
    expect(shown.scrollIntoView).not.toHaveBeenCalled();
    expect(revealOnPhone(null, () => ({ matches: false }))).toBe(false);
  });

  it("does not animate for someone who asked for less motion", () => {
    const shown = panel();
    revealOnPhone(shown, () => ({ matches: false }), true);
    expect(shown.scrollIntoView).toHaveBeenCalledWith({ block: "start", behavior: "auto" });
  });
});
