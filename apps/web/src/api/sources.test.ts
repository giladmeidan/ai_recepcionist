import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { addWebsite, readSources } from "./sources";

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

const site = { ...one, kind: "website", name: "dana.co.il", status: "queued" };

// What asking for a website came to (T207 review Q11): the status maps to a result, an error code of the API passes
// through, and a body that is not ours is a refusal with no code (whether it was stored is not known).
describe("addWebsite", () => {
  it("posts the address as typed to the website route and gives the source back", async () => {
    const fetcher = answering(201, { source: site, duplicate: false });
    expect(await addWebsite("tok", ID, " dana.co.il ", options(fetcher))).toEqual({
      status: "ok",
      source: site,
      duplicate: false,
    });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe(`http://127.0.0.1:8046/v1/businesses/${ID}/sources/website`);
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ address: " dana.co.il " });
  });

  it("answers 200 as a duplicate when the API says so, and 201 as new", async () => {
    const again = await addWebsite(
      "tok",
      ID,
      "dana.co.il",
      options(answering(200, { source: site, duplicate: true })),
    );
    expect(again).toMatchObject({ status: "ok", duplicate: true });
    const fresh = await addWebsite(
      "tok",
      ID,
      "dana.co.il",
      options(answering(201, { source: site })),
    );
    expect(fresh).toMatchObject({ status: "ok", duplicate: false });
  });

  it("answers 401 as signed out", async () => {
    expect(await addWebsite("tok", ID, "x.co.il", options(answering(401)))).toEqual({
      status: "unauthenticated",
    });
  });

  it.each([
    [400, "address_invalid"],
    [409, "website_in_progress"],
    [429, "upload_limit"],
    [403, "forbidden"],
  ])("passes the code of a %i through", async (status, code) => {
    const fetcher = answering(status, { error: { code, message: "x" } });
    expect(await addWebsite("tok", ID, "x.co.il", options(fetcher))).toEqual({
      status: "refused",
      code,
    });
  });

  it("is 'unavailable' for an error with no code, and no code at all when no answer came", async () => {
    expect(await addWebsite("tok", ID, "x.co.il", options(answering(503)))).toEqual({
      status: "refused",
      code: "unavailable",
    });
    const down = vi.fn(async () => {
      throw new TypeError("fetch failed");
    });
    expect(await addWebsite("tok", ID, "x.co.il", options(down))).toEqual({
      status: "refused",
      code: null,
    });
  });

  it("does not trust a success whose body is not a source: refused, code unknown", async () => {
    for (const body of [{ duplicate: false }, { source: { id: 1 } }, "no", null]) {
      const answer = await addWebsite("tok", ID, "x.co.il", options(answering(201, body)));
      expect(answer).toEqual({ status: "refused", code: null });
    }
  });

  it("never calls the API for an id that is not a UUID", async () => {
    const fetcher = answering(201, { source: site });
    expect(await addWebsite("tok", "../x", "x.co.il", options(fetcher))).toEqual({
      status: "refused",
      code: "not_found",
    });
    expect(fetcher).not.toHaveBeenCalled();
  });
});
