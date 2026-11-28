import { afterEach, describe, expect, it, vi } from "vitest";
import {
  AUTH_DEADLINE_MS,
  AUTH_FETCH_TIMEOUT_MS,
  AuthTimeoutError,
  createTimeoutFetch,
  withDeadline,
} from "./auth-timeout";

afterEach(() => vi.unstubAllGlobals());

// An Auth call that never answers, until its signal aborts.
const hung = (_input: unknown, init?: RequestInit) =>
  new Promise<Response>((_resolve, reject) => {
    init?.signal?.addEventListener("abort", () => reject(init.signal?.reason));
  });

describe("the Auth deadlines", () => {
  it("stay well under the API's 8 s timeout, and the per-call one under the whole", () => {
    expect(AUTH_FETCH_TIMEOUT_MS).toBeLessThan(AUTH_DEADLINE_MS);
    expect(AUTH_DEADLINE_MS).toBeLessThanOrEqual(5000);
  });
});

describe("createTimeoutFetch", () => {
  it("passes a signal that aborts a call that never answers", async () => {
    await expect(
      createTimeoutFetch(20, hung as typeof fetch)("http://auth.test/x"),
    ).rejects.toMatchObject({
      name: "TimeoutError",
    });
  });

  it("keeps the caller's own signal working too", async () => {
    const controller = new AbortController();
    const call = createTimeoutFetch(10_000, hung as typeof fetch)("http://auth.test/x", {
      signal: controller.signal,
    });
    controller.abort(new Error("caller gave up"));
    await expect(call).rejects.toThrow("caller gave up");
  });

  it("passes the answer through when Auth is quick, and keeps the other options", async () => {
    const base = vi.fn(async () => new Response("ok"));
    const response = await createTimeoutFetch(1000, base as unknown as typeof fetch)(
      "http://auth.test/x",
      {
        method: "POST",
        headers: { a: "b" },
      },
    );
    expect(await response.text()).toBe("ok");
    const init = (base.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect(init.method).toBe("POST");
    expect(init.signal).toBeInstanceOf(AbortSignal);
  });

  it("uses the global fetch of the moment when no base is given", async () => {
    const stub = vi.fn(async () => new Response("from the stub"));
    vi.stubGlobal("fetch", stub);
    await createTimeoutFetch()("http://auth.test/x");
    expect(stub).toHaveBeenCalledTimes(1);
  });
});

describe("withDeadline", () => {
  it("gives the answer of a quick call", async () => {
    await expect(withDeadline(Promise.resolve(5), 1000)).resolves.toBe(5);
  });

  it("gives up on a call that goes on (auth-js retries a failed refresh for about 25 s)", async () => {
    await expect(withDeadline(new Promise(() => {}), 20)).rejects.toBeInstanceOf(AuthTimeoutError);
  });

  it("passes the error of a call that fails", async () => {
    await expect(withDeadline(Promise.reject(new Error("boom")), 1000)).rejects.toThrow("boom");
  });
});
