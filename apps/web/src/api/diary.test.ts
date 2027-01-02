// The diary's client (T348): the year is read in calls of at most 62 days, and every write ends as one status the
// screen has words for.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  addAppointment,
  addTimeOff,
  cancelAppointment,
  markNoShow,
  moveAppointment,
  readFreeTimes,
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

  // T373: the gift travels beside the appointments, by id.
  it("carries the gift's marks through, merged over the calls", async () => {
    const mark = { visit: 5, due: true, given: false, refusal: null };
    let calls = 0;
    const fetcher = vi.fn<Fetch>(async () => {
      calls += 1;
      return Response.json({
        appointments: [],
        gift: {
          visits: 5,
          gift: "x",
          marks: { [`a${calls}`]: mark },
          due_today: calls === 1 ? 2 : 0,
        },
      });
    });
    const from = new Date("2027-01-01T00:00:00Z");
    const to = new Date("2027-04-01T00:00:00Z");
    expect(await readAppointments(TOKEN, ID, from, to, options(fetcher))).toMatchObject({
      status: "ok",
      gift: { visits: 5, gift: "x", marks: { a1: mark, a2: mark }, due_today: 2 },
    });
  });

  it.each([
    ["off", null],
    ["absent", undefined],
    ["not in the contract's shape", { visits: "5", marks: [] }],
  ])("has no gift when it is %s, and the day is read all the same", async (_name, gift) => {
    const fetcher = vi.fn<Fetch>(async () => Response.json({ appointments: [], gift }));
    const from = new Date("2027-01-01T00:00:00Z");
    const to = new Date("2027-01-02T00:00:00Z");
    expect(await readAppointments(TOKEN, ID, from, to, options(fetcher))).toEqual({
      status: "ok",
      entries: [],
      gift: null,
    });
  });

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

  // T354: until the switch has its page, only a business with nothing to decide on.
  const KINDS = ["appointments", "events", "removed", "cancelled_here", "gone", "not_read"];
  const SEEN = {
    seen_at: "2027-01-05T08:00:00Z",
    fingerprint: "a".repeat(64),
    ...Object.fromEntries(KINDS.map((name) => [name, [] as unknown[]])),
  };
  const inTurn = (...bodies: unknown[]) => {
    const fetcher = vi.fn<Fetch>();
    for (const body of bodies) {
      fetcher.mockResolvedValueOnce(new Response(JSON.stringify(body), { status: 200 }));
    }
    return fetcher;
  };

  it("moves to our diary by pressing on the list as it is now, and says when it is refused", async () => {
    const fetcher = inTurn({ outcome: "changed", seen: SEEN }, { outcome: "switched" });
    expect(await setDiaryMode(TOKEN, ID, "own", options(fetcher))).toEqual({ status: "ok" });
    expect(fetcher.mock.calls[1]).toMatchObject([`${BASE}/switch`, { method: "POST" }]);
    expect(JSON.parse(String(fetcher.mock.calls[1]![1].body))).toEqual({
      seen_at: SEEN.seen_at,
      fingerprint: SEEN.fingerprint,
    });
    const refused = answering(409, error("diary_mode_refused"));
    expect(await setDiaryMode(TOKEN, ID, "own", options(refused))).toEqual({
      status: "mode_refused",
    });
  });

  it.each(KINDS)("does not move over %s that the owner has not seen", async (name) => {
    const fetcher = inTurn({ outcome: "changed", seen: { ...SEEN, [name]: [{}] } });
    expect(await setDiaryMode(TOKEN, ID, "own", options(fetcher))).toEqual({ status: "error" });
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("goes back to Google only with no appointment ahead", async () => {
    const fetcher = inTurn({ total: 0 }, { mode: "google" });
    expect(await setDiaryMode(TOKEN, ID, "google", options(fetcher))).toEqual({ status: "ok" });
    expect(fetcher.mock.calls.map(([url]) => url)).toEqual([
      `${BASE}/switch/back`,
      `${BASE}/switch/back/leave`,
    ]);
    const ahead = inTurn({ total: 1 });
    expect(await setDiaryMode(TOKEN, ID, "google", options(ahead))).toEqual({ status: "error" });
    expect(ahead).toHaveBeenCalledTimes(1);
  });
});

// T349: the appointments themselves.
describe("appointments", () => {
  const APPOINTMENT = { id: OTHER, starts_at: "2027-01-05T08:00:00Z", status: "booked" };
  const ADD = {
    request_key: OTHER,
    staff_id: OTHER,
    service_id: OTHER,
    starts_at: "2027-01-05T08:00:00.000Z",
    customer_name: "דנה",
    phone: "0500000000",
    outside_rules: false,
  };
  const refusal = (code: string, type?: string) => ({
    error: { code, message: "x", details: type ? [{ loc: ["body"], type, msg: "x" }] : null },
  });

  it("asks for one day's free times at the desk, for one person or for all", async () => {
    const fetcher = answering(200, { staff: [], duration_minutes: 30 });
    const asked = { serviceId: OTHER, day: "2027-01-05" };
    expect(await readFreeTimes(TOKEN, ID, { ...asked, staffId: null }, options(fetcher))).toEqual({
      status: "ok",
      minutes: 30,
      free: [],
    });
    await readFreeTimes(TOKEN, ID, { ...asked, staffId: OTHER }, options(fetcher));
    const query = `service_id=${OTHER}&first_day=2027-01-05&last_day=2027-01-05&for_customer=false`;
    expect(fetcher.mock.calls.map((call) => call[0])).toEqual([
      `${BASE}/free-times?${query}`,
      `${BASE}/free-times?${query}&staff_id=${OTHER}`,
    ]);
    await readFreeTimes(TOKEN, ID, { ...asked, staffId: OTHER, moving: OTHER }, options(fetcher));
    expect(fetcher.mock.calls[2]![0]).toBe(
      `${BASE}/free-times?${query}&staff_id=${OTHER}&moving=${OTHER}`,
    );
  });

  it("takes a new appointment (201) and the one the same key made (200) alike", async () => {
    for (const status of [201, 200]) {
      expect(await addAppointment(TOKEN, ID, ADD, options(answering(status, APPOINTMENT)))).toEqual(
        {
          status: "ok",
          appointment: APPOINTMENT,
        },
      );
    }
  });

  it("sends a move, a cancel and a no-show to their routes", async () => {
    const fetcher = answering(200, APPOINTMENT);
    await moveAppointment(
      TOKEN,
      ID,
      OTHER,
      { starts_at: ADD.starts_at, staff_id: OTHER, outside_rules: false },
      options(fetcher),
    );
    await cancelAppointment(TOKEN, ID, OTHER, options(fetcher));
    await markNoShow(TOKEN, ID, OTHER, false, options(fetcher));
    expect(fetcher.mock.calls.map((call) => [call[0], call[1].method, call[1].body])).toEqual([
      [`${BASE}/appointments/${OTHER}/move`, "POST", expect.stringContaining('"starts_at"')],
      [`${BASE}/appointments/${OTHER}/cancel`, "POST", undefined],
      [`${BASE}/appointments/${OTHER}/no-show`, "POST", '{"no_show":false}'],
    ]);
  });

  it.each([
    [409, refusal("diary_off"), { status: "diary_off" }],
    [409, refusal("time_taken"), { status: "time_taken" }],
    [409, refusal("time_not_free", "outside_hours"), { status: "time_not_free" }],
    [409, refusal("appointment_state", "cancelled"), { status: "was_cancelled" }],
    [409, refusal("appointment_state", "no_show"), { status: "was_no_show" }],
    [409, refusal("appointment_state", "not_started"), { status: "not_started" }],
    [409, refusal("appointment_state", "key_used"), { status: "key_used" }],
    [422, error("validation_error", ["body", "phone"]), { status: "invalid", fields: ["phone"] }],
    [403, error("forbidden"), { status: "forbidden" }],
    [404, error("not_found"), { status: "not_found" }],
    [429, error("rate_limited"), { status: "too_many" }],
    [503, error("unavailable"), { status: "unavailable" }],
    [401, error("unauthenticated"), { status: "unauthenticated" }],
    [500, error("internal_error"), { status: "error" }],
  ])("says what a %s was: %j", async (status, body, expected) => {
    expect(await addAppointment(TOKEN, ID, ADD, options(answering(status, body)))).toEqual(
      expected,
    );
    expect(logged()).not.toContain("דנה");
    expect(logged()).not.toContain("0500000000");
  });

  it("sends nothing for an id that is no id", async () => {
    const fetcher = answering(200, APPOINTMENT);
    expect(await cancelAppointment(TOKEN, ID, "../x", options(fetcher))).toEqual({
      status: "error",
    });
    expect(fetcher).not.toHaveBeenCalled();
  });
});
