// The one question the sidebar asks after a move between pages (T371): a good answer once, an abort, and sign-out.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { askMenu } from "./menu-numbers";
import { announceSignOut, CALL_TIMEOUT_MS, SIGN_OUT } from "./poller";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

function start(reply: (signal: AbortSignal) => Promise<Response>) {
  const page = new EventTarget() as Document;
  const remove = vi.spyOn(page, "removeEventListener");
  const onAnswer = vi.fn();
  const fetcher = vi.fn((_url: string, init: RequestInit) => reply(init.signal!));
  const stop = askMenu("/menu", onAnswer, {
    fetch: fetcher as unknown as typeof fetch,
    page,
    Channel: undefined,
  });
  return { page, remove, onAnswer, fetcher, stop };
}
const settle = () => vi.advanceTimersByTimeAsync(0);
const answer = (status: number, body: unknown) => () =>
  Promise.resolve(new Response(JSON.stringify(body), { status }));
// Answers after a second, abort or not: the late answer of a call that was given up.
const late = () =>
  new Promise<Response>((resolve) =>
    setTimeout(() => resolve(Response.json({ suggestions: 1, chats: 1, diary: true })), 1000),
  );

describe("askMenu", () => {
  it("asks once, with no cache and no redirect followed, and hands over the numbers", async () => {
    const body = { suggestions: 2, chats: 0, diary: true };
    const asked = start(answer(200, body));
    await settle();
    expect(asked.fetcher).toHaveBeenCalledExactlyOnceWith(
      "/menu",
      expect.objectContaining({ cache: "no-store", redirect: "manual" }),
    );
    expect(asked.onAnswer.mock.calls).toEqual([[body]]);
    expect(asked.remove).toHaveBeenCalledWith(SIGN_OUT, expect.any(Function));
  });

  it("reads what is missing or malformed as not known", async () => {
    const asked = start(answer(200, { suggestions: -1, chats: "3" }));
    await settle();
    expect(asked.onAnswer.mock.calls).toEqual([[{ suggestions: null, chats: null, diary: null }]]);
  });

  it.each([
    ["a 401", answer(401, {})],
    ["a 503", answer(503, {})],
    ["a body that is no object", answer(200, null)],
    ["no answer", () => Promise.reject(new Error("offline"))],
  ])("says nothing on %s", async (_name, reply) => {
    const asked = start(reply);
    await settle();
    expect(asked.onAnswer).not.toHaveBeenCalled();
  });

  it("drops a late answer once it is stopped, or sign-out is pressed", async () => {
    const stopped = start(late);
    stopped.stop();
    const left = start(late);
    announceSignOut(left.page, undefined);
    await vi.advanceTimersByTimeAsync(2000);
    for (const { fetcher, onAnswer } of [stopped, left]) {
      expect(fetcher.mock.calls[0]![1].signal!.aborted).toBe(true);
      expect(onAnswer).not.toHaveBeenCalled();
    }
  });

  it("gives a hung call up after its time", async () => {
    const asked = start(() => new Promise(() => undefined));
    await vi.advanceTimersByTimeAsync(CALL_TIMEOUT_MS);
    expect(asked.fetcher.mock.calls[0]![1].signal!.aborted).toBe(true);
  });
});
