import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MAX_REFRESHES, REFRESH_MS } from "./constants";
import { stillOnItsWay, watchDelivery } from "./watch";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("the watch on a reply that is on its way", () => {
  it("asks for the page again every 3 seconds, and stops after its tries", () => {
    const refresh = vi.fn();
    watchDelivery(refresh);
    vi.advanceTimersByTime(REFRESH_MS * 2);
    expect(refresh).toHaveBeenCalledTimes(2);
    vi.advanceTimersByTime(REFRESH_MS * 100);
    expect(refresh).toHaveBeenCalledTimes(MAX_REFRESHES);
  });

  it("says so when it gives up with the reply still on its way, and not when the screen goes away", () => {
    const onStop = vi.fn();
    watchDelivery(vi.fn(), { onStop });
    vi.advanceTimersByTime(REFRESH_MS * (MAX_REFRESHES - 1));
    expect(onStop).not.toHaveBeenCalled();
    vi.advanceTimersByTime(REFRESH_MS);
    expect(onStop).toHaveBeenCalledTimes(1);
    const away = vi.fn();
    watchDelivery(vi.fn(), { onStop: away })();
    vi.advanceTimersByTime(REFRESH_MS * 100);
    expect(away).not.toHaveBeenCalled();
  });

  it("stops at once when the screen goes away", () => {
    const refresh = vi.fn();
    const stop = watchDelivery(refresh);
    vi.advanceTimersByTime(REFRESH_MS);
    stop();
    vi.advanceTimersByTime(REFRESH_MS * 10);
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("is for a reply that is queued or pending, and for none that went out, failed or is unknown", () => {
    const of = (...statuses: string[]) =>
      statuses.map((delivery_status) => ({ delivery_status }) as never);
    expect(stillOnItsWay(of("sent", "queued"))).toBe(true);
    expect(stillOnItsWay(of("pending"))).toBe(true);
    for (const status of ["sent", "delivered", "read", "failed", "unknown"]) {
      expect(stillOnItsWay(of(status)), status).toBe(false);
    }
    expect(stillOnItsWay([])).toBe(false);
  });
});
