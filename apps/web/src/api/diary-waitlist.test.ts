// The web's calls for the waiting list (T394): the paths, and what each refusal becomes.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { addAppointment } from "./diary";
import {
  addToWaitlist,
  countWaitlist,
  markCalled,
  readWaitlist,
  removeFromWaitlist,
  switchWaitlist,
  type WaitlistRequest,
} from "./diary-waitlist";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const ROW = "11111111-1111-4111-8111-111111111111";
const TOKEN = "tok";
type Fetch = (url: string, init?: RequestInit) => Promise<Response>;
const options = (fetcher: Fetch) => ({
  fetch: fetcher as typeof fetch,
  env: { API_BASE_URL: "http://api.test" },
});
const answering = (status: number, body?: unknown) =>
  vi.fn<Fetch>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const refusal = (code: string) => ({ error: { code, details: [] } });
const list = `http://api.test/v1/businesses/${ID}/diary/waitlist`;
const REQUEST = { customer_name: "מיכל לוי", phone: "0525550118" } as WaitlistRequest;

const logged = vi.spyOn(console, "error");
beforeEach(() => {
  logged.mockReset().mockImplementation(() => {});
});
afterEach(() => vi.clearAllMocks());

it("reads the list and the count, and refuses another shape", async () => {
  const view = { on: true, rows: [] };
  const read = answering(200, view);
  expect(await readWaitlist(TOKEN, ID, options(read))).toEqual({ status: "ok", list: view });
  expect(read.mock.calls[0]![0]).toBe(list);
  const count = answering(200, { waiting: 5, fits: 2 });
  expect(await countWaitlist(TOKEN, ID, options(count))).toEqual({
    status: "ok",
    count: { waiting: 5, fits: 2 },
  });
  expect(count.mock.calls[0]![0]).toBe(`${list}/count`);
  for (const call of [readWaitlist, countWaitlist]) {
    expect(await call(TOKEN, ID, options(answering(200, {})))).toEqual({ status: "error" });
    expect(await call(TOKEN, ID, options(answering(404, {})))).toEqual({ status: "not_found" });
    expect(await call(TOKEN, "no", options(answering(200, view)))).toEqual({ status: "error" });
  }
});

describe("writes", () => {
  it("adds, marks, removes and switches at their own paths", async () => {
    const added = { row: { id: ROW }, replaced: true };
    const sent: [string, string | undefined, unknown][] = [];
    const call = async (run: (o: ReturnType<typeof options>) => Promise<unknown>, reply: Fetch) => {
      const fetcher = vi.fn(reply);
      const result = await run(options(fetcher));
      const [url, init] = fetcher.mock.calls[0]!;
      sent.push([url, init?.method, init?.body ? JSON.parse(init.body as string) : null]);
      return result;
    };
    expect(await call((o) => addToWaitlist(TOKEN, ID, REQUEST, o), answering(201, added))).toEqual({
      status: "ok",
      added,
    });
    const press = { starts_at: "2027-01-07T17:00:00+02:00", called: true };
    await call((o) => markCalled(TOKEN, ID, ROW, press, o), answering(200, { id: ROW }));
    expect(await call((o) => removeFromWaitlist(TOKEN, ID, ROW, o), answering(204))).toEqual({
      status: "ok",
    });
    await call((o) => switchWaitlist(TOKEN, ID, false, o), answering(200, {}));
    expect(sent).toEqual([
      [list, "POST", REQUEST],
      [`${list}/${ROW}/called`, "POST", press],
      [`${list}/${ROW}`, "DELETE", null],
      [`${list}/switch`, "PUT", { on: false }],
    ]);
  });

  it.each([
    [409, refusal("waitlist_off"), "waitlist_off"],
    [409, refusal("diary_off"), "diary_off"],
    [409, refusal("diary_paused"), "paused"],
    [409, refusal("entry_limit_reached"), "limit"],
    [404, refusal("not_found"), "not_found"],
    [429, refusal("rate_limited"), "too_many"],
    [403, refusal("forbidden"), "forbidden"],
    [503, undefined, "unavailable"],
  ])("gives %i %j as %s, and logs no name or number", async (status, body, expected) => {
    const fetcher = answering(status, body);
    expect(await addToWaitlist(TOKEN, ID, REQUEST, options(fetcher))).toEqual({
      status: expected,
    });
    expect(JSON.stringify(logged.mock.calls)).not.toMatch(/מיכל|052555/);
  });
});

it("says that the request a booking was saved from is gone", async () => {
  const gone = answering(409, refusal("waitlist_gone"));
  expect(await addAppointment(TOKEN, ID, {} as never, options(gone))).toEqual({
    status: "waitlist_gone",
  });
});
