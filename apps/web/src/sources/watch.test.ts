import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ended, watchSources } from "./watch";
import type { SourceView } from "./view";

const source = (over: Partial<SourceView> = {}): SourceView => ({
  id: "55555555-5555-4555-8555-555555555555",
  kind: "website",
  name: "dana-salon.example",
  file_type: null,
  size_bytes: null,
  status: "queued",
  failure_code: null,
  pages: 0,
  characters: 0,
  pages_without_text: 0,
  suggested_count: 0,
  known_count: 0,
  dropped_count: 0,
  over_cap_count: 0,
  rejected_before_count: 0,
  address: "https://dana-salon.example/",
  pages_not_read: 0,
  suggested_kinds: {},
  finished_at: null,
  created_at: "2026-12-06T10:00:00Z",
  updated_at: "2026-12-06T10:01:00Z",
  ...over,
});

describe("what ended since the last list", () => {
  it("is a source that was queued or reading and is now done, failed or stuck, and nothing else", () => {
    const before = [
      source({ id: "a", status: "queued" }),
      source({ id: "b", status: "reading" }),
      source({ id: "c", status: "reading" }),
      source({ id: "d", status: "done" }),
      source({ id: "e", status: "stalled" }),
    ];
    const now = [
      source({ id: "a", status: "done" }),
      source({ id: "b", status: "failed" }),
      source({ id: "c", status: "reading" }),
      source({ id: "d", status: "done" }),
      source({ id: "e", status: "failed" }),
      source({ id: "f", status: "done" }), // not known before: it was not being read here
    ];
    expect(ended(before, now).map(({ id }) => id)).toEqual(["a", "b"]);
    expect(ended(null, now)).toEqual([]);
  });
});

describe("an upload among the sources", () => {
  it("is told when it ends, from any step of the way", () => {
    const before = [
      source({ id: "a", status: "uploading" }),
      source({ id: "b", status: "uploading" }),
      source({ id: "c", status: "uploading" }),
    ];
    const now = [
      source({ id: "a", status: "failed", failure_code: "upload_unfinished" }),
      source({ id: "b", status: "done" }),
      source({ id: "c", status: "queued" }),
    ];
    expect(ended(before, now).map(({ id }) => id)).toEqual(["a", "b"]);
  });
});

// The poll the setup screen runs when the owner is on another step, and the panel runs on the step: a reading that ends
// is told once, and the list it brings is the screen's new list (so the chat gains the bubble with no reload).
describe("watching the list while a reading goes on", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  function run(answers: (SourceView[] | null)[]) {
    let shown: SourceView[] = [source({ status: "queued" })];
    const told: string[] = [];
    const unread = vi.fn();
    const read = vi.fn(async () => answers.shift() ?? null);
    const stop = watchSources({
      read,
      known: () => shown,
      onSources: (list) => (shown = list),
      onEnded: (one) => told.push(`${one.name} ${one.status}`),
      onUnread: unread,
    });
    return { read, stop, told, unread, shown: () => shown };
  }

  it("asks every 2 seconds, tells the end once, and the list it read becomes the screen's", async () => {
    const done = source({
      status: "done",
      suggested_count: 2,
      finished_at: "2026-12-06T10:02:00Z",
    });
    const { read, stop, told, shown } = run([[source({ status: "reading" })], [done], [done]]);
    await vi.advanceTimersByTimeAsync(1_999);
    expect(read).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(read).toHaveBeenCalledTimes(1);
    expect(told).toEqual([]);
    expect(shown()[0]!.status).toBe("reading");
    await vi.advanceTimersByTimeAsync(2_000);
    expect(told).toEqual(["dana-salon.example done"]);
    expect(shown()).toEqual([done]);
    // The next poll (the caller stops it when nothing is active, but even then) tells nothing twice.
    await vi.advanceTimersByTimeAsync(2_000);
    expect(told).toHaveLength(1);
    stop();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(read).toHaveBeenCalledTimes(3);
  });

  it("a list that could not be read is said and changes nothing; the next poll asks again", async () => {
    const { read, stop, told, unread, shown } = run([null, [source({ status: "failed" })]]);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(unread).toHaveBeenCalledTimes(1);
    expect(shown()[0]!.status).toBe("queued");
    await vi.advanceTimersByTimeAsync(2_000);
    expect(read).toHaveBeenCalledTimes(2);
    expect(told).toEqual(["dana-salon.example failed"]);
    stop();
  });

  it("a slow answer is not asked over", async () => {
    let release: (list: SourceView[]) => void = () => {};
    const read = vi.fn(() => new Promise<SourceView[]>((resolve) => (release = resolve)));
    const stop = watchSources({
      read,
      known: () => [],
      onSources: () => {},
      onEnded: () => {},
    });
    await vi.advanceTimersByTimeAsync(6_000);
    expect(read).toHaveBeenCalledTimes(1);
    release([]);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(read).toHaveBeenCalledTimes(2);
    stop();
  });
});
