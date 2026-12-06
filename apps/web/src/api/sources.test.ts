import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readSources } from "./sources";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const options = (fetcher: unknown) => ({
  fetch: fetcher as typeof fetch,
  env: { API_BASE_URL: "http://127.0.0.1:8046" },
});
const answering = (status: number, body?: unknown) =>
  vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const one = { id: ID, name: "מחירון.pdf", status: "done" };

beforeEach(() => void vi.spyOn(console, "error").mockImplementation(() => {}));
afterEach(() => vi.restoreAllMocks());

describe("readSources", () => {
  it("gives the list the API answers, from the sources route", async () => {
    const fetcher = answering(200, { sources: [one] });
    expect(await readSources("tok", ID, options(fetcher))).toEqual({
      status: "ok",
      sources: [one],
    });
    expect(fetcher.mock.calls[0]![0]).toBe(`http://127.0.0.1:8046/v1/businesses/${ID}/sources`);
  });

  it.each([
    [401, "unauthenticated"],
    [404, "not_found"],
    [503, "error"],
  ])("answers %i as %s", async (status, expected) => {
    expect((await readSources("tok", ID, options(answering(status)))).status).toBe(expected);
  });

  it("does not trust a list with a status it does not know", async () => {
    const odd = answering(200, { sources: [{ ...one, status: "exploded" }] });
    expect((await readSources("tok", ID, options(odd))).status).toBe("error");
  });

  it("never calls the API for an id that is not a UUID", async () => {
    const fetcher = answering(200, { sources: [] });
    expect((await readSources("tok", "../x", options(fetcher))).status).toBe("error");
    expect(fetcher).not.toHaveBeenCalled();
  });
});
