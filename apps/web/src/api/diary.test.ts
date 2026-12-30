// The diary's client (T348): the year is read in calls of at most 62 days, and every write ends as one status the
// screen has words for.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  addTimeOff,
  readAppointments,
  readDiaryMode,
  readDiaryStaff,
  readTimeOff,
  removeTimeOff,
  saveDiaryStaff,
  setDiaryMode,
} from "./diary";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const OTHER = "11111111-1111-4111-8111-111111111111";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const BASE = `http://127.0.0.1:8046/v1/businesses/${ID}/diary`;

type Fetch = (url: string, init: RequestInit) => Promise<Response>;
const answering = (status: number, body?: unknown) =>
  vi.fn<Fetch>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const options = (fetcher: unknown) => ({ fetch: fetcher as typeof fetch, env: ENV });
const error = (code: string, loc?: unknown[]) => ({
  error: { code, message: "x", details: loc ? [{ loc, type: "x", msg: "x" }] : null },
});
const logged = () =>
  vi
    .mocked(console.error)
    .mock.calls.map((call) => call.join(" "))
    .join("\n");

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

const PERSON = {
  id: OTHER,
  name: "נועה",
  is_active: true,
  employee_id: null,
  service_ids: [],
  hours: [],
  upcoming_appointments: 0,
};
const REQUEST = {
  name: "נועה",
  is_active: true,
  employee_id: null,
  service_ids: [],
  hours: [],
};

describe("reads", () => {
  it("gives the mode and the staff", async () => {
    expect(await readDiaryMode(TOKEN, ID, options(answering(200, { mode: "own" })))).toEqual({
      status: "ok",
      mode: "own",
    });
    expect(await readDiaryMode(TOKEN, ID, options(answering(200, { mode: "odd" })))).toEqual({
      status: "error",
    });
    expect(await readDiaryStaff(TOKEN, ID, options(answering(200, { staff: [PERSON] })))).toEqual({
      status: "ok",
      staff: [PERSON],
    });
  });

  it.each([
    ["time off", readTimeOff, "time-off", "time_off"],
    ["appointments", readAppointments, "appointments", "appointments"],
  ] as const)(
    "reads a year of %s in calls of at most 62 days, each entry once, earliest first",
    async (_name, readRange, path, key) => {
      const late = { id: "b", starts_at: "2027-06-01T00:00:00+03:00" };
      // It lies across two windows, so both answer with it.
      const early = { id: "a", starts_at: "2027-03-01T00:00:00+02:00" };
      const fetcher = vi.fn<Fetch>(async () => Response.json({ [key]: [late, early] }));
      const from = new Date("2027-01-01T00:00:00Z");
      const to = new Date("2028-01-01T00:00:00Z");
      const result = await readRange(TOKEN, ID, from, to, options(fetcher));
      expect(result).toMatchObject({ status: "ok", entries: [early, late] });
      expect(fetcher).toHaveBeenCalledTimes(6);
      const asked = fetcher.mock.calls.map(([url]) => new URL(url));
      expect(asked[0]!.pathname).toBe(`/v1/businesses/${ID}/diary/${path}`);
      expect(asked[0]!.searchParams.get("from")).toBe(from.toISOString());
      expect(asked.at(-1)!.searchParams.get("to")).toBe(to.toISOString());
    },
  );

  it("is one error when any of the calls fails", async () => {
    let calls = 0;
    const fetcher = vi.fn<Fetch>(async () =>
      ++calls === 3 ? new Response("", { status: 500 }) : Response.json({ time_off: [] }),
    );
    const year = [new Date("2027-01-01T00:00:00Z"), new Date("2028-01-01T00:00:00Z")] as const;
    expect(await readTimeOff(TOKEN, ID, ...year, options(fetcher))).toEqual({ status: "error" });
  });
});

describe("writes", () => {
  const save = (fetcher: unknown, staffId: string | null = null) =>
    saveDiaryStaff(TOKEN, ID, staffId, REQUEST, options(fetcher));

  it("adds with a POST and replaces with a PUT, the body whole", async () => {
    const added = answering(201, PERSON);
    expect(await save(added)).toEqual({ status: "ok", person: PERSON });
    expect(added.mock.calls[0]).toMatchObject([`${BASE}/staff`, { method: "POST" }]);
    expect(JSON.parse(added.mock.calls[0]![1].body as string)).toEqual(REQUEST);
    const saved = answering(200, PERSON);
    await save(saved, OTHER);
    expect(saved.mock.calls[0]).toMatchObject([`${BASE}/staff/${OTHER}`, { method: "PUT" }]);
  });

  it.each([
    [403, error("forbidden"), { status: "forbidden" }],
    [404, error("not_found"), { status: "not_found" }],
    [409, error("entry_limit_reached"), { status: "limit" }],
    [429, error("rate_limited"), { status: "too_many" }],
    [422, error("validation_error", ["body", "name"]), { status: "invalid", fields: ["name"] }],
    [503, error("database_unavailable"), { status: "unavailable" }],
    [500, error("internal_error"), { status: "error" }],
  ])("a %s is said as itself", async (status, body, expected) => {
    expect(await save(answering(status, body))).toEqual(expected);
  });

  it("no answer is unavailable, and nothing typed is logged", async () => {
    const dead = vi.fn(async () => {
      throw new TypeError("refused");
    });
    expect(await save(dead)).toEqual({ status: "unavailable" });
    await save(answering(422, error("validation_error", ["body", "name"])));
    expect(logged()).not.toContain(REQUEST.name);
    expect(logged()).not.toContain("SECRET");
  });

  it("adds and removes time off, and gives the API's own affected list", async () => {
    const added = { time_off: { id: OTHER }, affected: [{ id: "a" }] };
    const body = {
      staff_id: null,
      starts_at: "2027-01-09T22:00:00.000Z",
      ends_at: "2027-01-10T22:00:00.000Z",
    };
    const fetcher = answering(201, added);
    expect(await addTimeOff(TOKEN, ID, body, options(fetcher))).toEqual({
      status: "ok",
      added,
    });
    expect(fetcher.mock.calls[0]).toMatchObject([`${BASE}/time-off`, { method: "POST" }]);
    const gone = answering(204);
    expect(await removeTimeOff(TOKEN, ID, OTHER, options(gone))).toEqual({ status: "ok" });
    expect(gone.mock.calls[0]).toMatchObject([`${BASE}/time-off/${OTHER}`, { method: "DELETE" }]);
  });

  it("switches the mode, and says when it is refused", async () => {
    const fetcher = answering(200, { mode: "own" });
    expect(await setDiaryMode(TOKEN, ID, "own", options(fetcher))).toEqual({ status: "ok" });
    expect(fetcher.mock.calls[0]).toMatchObject([`${BASE}/mode`, { method: "PUT" }]);
    const refused = answering(409, error("diary_mode_refused"));
    expect(await setDiaryMode(TOKEN, ID, "own", options(refused))).toEqual({
      status: "mode_refused",
    });
  });
});
