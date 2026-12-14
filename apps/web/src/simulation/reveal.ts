// On a phone the chosen scenario's chat and checks sit below the whole list, so choosing a row shows nothing in view
// (T306 review, UX 1). The screen brings the detail into view when the choice changes, and moves focus to it so a keyboard
// user is where the news is. On a wide screen the detail is beside the list (sticky), so nothing moves.
export const WIDE = "(min-width: 1024px)";

type Panel = Pick<HTMLElement, "scrollIntoView" | "focus">;

export function revealOnPhone(
  panel: Panel | null,
  matches: (query: string) => { matches: boolean },
  reducedMotion = false,
): boolean {
  if (panel === null || matches(WIDE).matches) return false;
  panel.focus({ preventScroll: true });
  panel.scrollIntoView({ block: "start", behavior: reducedMotion ? "auto" : "smooth" });
  return true;
}
