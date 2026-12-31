import { describe, expect, it, vi } from "vitest";
import { afterSend, keyAfter, keyForPress, NO_DRAFT } from "./reply-key";

describe("the key of an owner's reply", () => {
  it("is made at the first press and reused by every retry of the same reply", () => {
    const make = vi.fn(() => "key-1");
    const first = keyForPress(null, make);
    expect(first).toBe("key-1");
    expect(keyForPress(first, make)).toBe("key-1");
    expect(keyForPress(first, make)).toBe("key-1");
    expect(make).toHaveBeenCalledTimes(1);
  });

  it("is kept after a failure of any kind, so the retry cannot write twice", () => {
    for (const status of [
      "idle",
      "refused",
      "invalid",
      "forbidden",
      "gone",
      "error",
      "unavailable",
    ]) {
      expect(keyAfter({ status } as never, "key-1"), status).toBe("key-1");
    }
  });

  it("is dropped once the API has stored the reply, so the next reply has its own key", () => {
    expect(keyAfter({ status: "sent" } as never, "key-1")).toBeNull();
    let n = 0;
    const make = () => `key-${++n}`;
    const one = keyForPress(null, make);
    const after = keyAfter({ status: "sent" } as never, one);
    expect(keyForPress(after, make)).not.toBe(one);
  });

  it("goes with the words of its chat: both are kept until stored, then both are gone (T360)", () => {
    const draft = { text: "שלום", key: "key-1" };
    expect(afterSend({ status: "unavailable" }, draft)).toEqual(draft);
    expect(afterSend({ status: "sent" }, draft)).toBe(NO_DRAFT);
  });
});
