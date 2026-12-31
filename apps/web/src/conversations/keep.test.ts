// What the open inbox keeps of the last draw when a new one could not read the list or the chat (T360).
import { describe, expect, it } from "vitest";
import type { InboxDetail } from "../api/conversations";
import { keepLast } from "./keep";

const detail = (id: string) => ({ conversation_id: id }) as InboxDetail;
const good = (chosen: string | null, over: Record<string, unknown> = {}) => ({
  page: chosen ?? "list",
  chosen,
  detail: chosen === null ? null : detail(chosen),
  detailProblem: null as "gone" | "error" | null,
  ...over,
});
const failedChat = (chosen: string) =>
  good(chosen, { detail: null, detailProblem: "error", page: "newer list" });

describe("keepLast", () => {
  it("shows a good draw as it is", () => {
    expect(keepLast(null, "v", good("a"))).toEqual({ view: "v", props: good("a"), stale: false });
  });

  it("has nothing to keep for a first load that failed", () => {
    expect(keepLast(null, "v", null)).toBeNull();
  });

  it("keeps the last screen when the list could not be read, and drops the mark at the next good draw", () => {
    const first = keepLast(null, "v", good("a"));
    const missed = keepLast(first, "v", null);
    expect(missed).toEqual({ view: "v", props: good("a"), stale: true });
    expect(keepLast(missed, "v", null)).toEqual(missed);
    expect(keepLast(missed, "v", good("a"))!.stale).toBe(false);
  });

  it("does not show another view's screen for a view that could not be read", () => {
    expect(keepLast(keepLast(null, "v", good("a")), "w", null)).toBeNull();
  });

  it("keeps the chat read before when only the chat could not be read, with the newer list", () => {
    const kept = keepLast(keepLast(null, "v", good("a")), "v", failedChat("a"))!;
    expect(kept.stale).toBe(true);
    expect(kept.props).toEqual(good("a", { page: "newer list" }));
    expect(keepLast(kept, "v", failedChat("a"))).toEqual(kept);
  });

  it("says the failure of another chat that was opened, and a chat that is gone", () => {
    const first = keepLast(null, "v", good("a"));
    expect(keepLast(first, "w", failedChat("b"))).toEqual({
      view: "w",
      props: failedChat("b"),
      stale: false,
    });
    const gone = good("a", { detail: null, detailProblem: "gone" });
    expect(keepLast(first, "v", gone)).toEqual({ view: "v", props: gone, stale: false });
  });
});
