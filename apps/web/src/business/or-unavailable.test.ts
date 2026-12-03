import { notFound, redirect } from "next/navigation";
import { afterEach, expect, it, vi } from "vitest";
import { orUnavailable } from "./or-unavailable";

const wrap = (action: () => Promise<string>) =>
  orUnavailable(action, (data) => `kept ${String(data.get("city"))}`);
const send = (action: () => Promise<string>) => {
  vi.stubGlobal("window", {});
  const data = new FormData();
  data.set("city", "חולון");
  return wrap(action)("idle", data);
};
afterEach(() => vi.unstubAllGlobals());

it("an answer is passed on", async () => {
  expect(await send(async () => "saved")).toBe("saved");
});

it("a call that fails becomes the unavailable state, made from what was sent", async () => {
  expect(await send(() => Promise.reject(new TypeError("Failed to fetch")))).toBe("kept חולון");
});

it.each([
  ["a redirect", async () => redirect("/he"), /^NEXT_REDIRECT/],
  ["a not-found", async () => notFound(), /^NEXT_HTTP_ERROR_FALLBACK;404/],
])("%s is Next's, and goes on", async (_name, action, digest) => {
  await expect(send(action)).rejects.toMatchObject({ digest: expect.stringMatching(digest) });
});

it("on the server it is the action itself, so the form can be sent before the JavaScript is there", () => {
  const action = async () => "saved";
  expect(wrap(action)).toBe(action);
});
