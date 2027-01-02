// The waiting list's server actions (T394): what each sends, what it comes to, and when the page is read again.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  addToWaitlist: vi.fn(),
  markCalled: vi.fn(),
  removeFromWaitlist: vi.fn(),
  switchWaitlist: vi.fn(),
}));
vi.mock("../api/diary-waitlist", () => api);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import {
  addToWaitlistAction,
  markCalledAction,
  removeFromWaitlistAction,
  switchWaitlistAction,
} from "./diary-waitlist-actions";

const ROW = "66666666-6666-4666-8666-666666666666";
const CUT = "11111111-1111-4111-8111-111111111111";
const START = { status: "idle" } as const;
const form = (fields: Record<string, string>, weekdays: number[] = []) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "he", business: ID, ...fields })) {
    data.set(name, value);
  }
  for (const weekday of weekdays) data.append("weekday", `${weekday}`);
  return data;
};
const ADD = {
  customer_name: "מיכל",
  phone: "052-555-0118",
  service_id: CUT,
  staff_id: "",
  any_time: "false",
  first_day: "2027-01-10",
  last_day: "2027-01-16",
  from_time: "16:00",
  until_time: "",
};

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  for (const call of Object.values(api)) call.mockResolvedValue({ status: "ok" });
});

it("adds what the form holds and hands back the request as stored", async () => {
  const added = { row: { id: ROW }, replaced: true };
  api.addToWaitlist.mockResolvedValue({ status: "ok", added });
  expect(await addToWaitlistAction(START, form(ADD, [5, 4]))).toEqual({
    status: "listed",
    ...added,
  });
  expect(api.addToWaitlist).toHaveBeenCalledWith("tok", ID, {
    customer_name: "מיכל",
    phone: "052-555-0118",
    service_id: CUT,
    staff_id: null,
    any_time: false,
    first_day: "2027-01-10",
    last_day: "2027-01-16",
    from_time: "16:00",
    until_time: null,
    weekdays: [4, 5],
  });
  expect(next.refresh).toHaveBeenCalledOnce();
});

it("marks, takes a mark back, removes and switches", async () => {
  const at = { waitlist_id: ROW, starts_at: "2027-01-07T17:00:00+02:00" };
  expect(await markCalledAction(START, form({ ...at, called: "true" }))).toEqual({
    status: "called",
  });
  expect(await markCalledAction(START, form({ ...at, called: "false" }))).toEqual({
    status: "uncalled",
  });
  expect(api.markCalled.mock.calls.map((call) => call[3].called)).toEqual([true, false]);
  expect(await removeFromWaitlistAction(START, form({ waitlist_id: ROW }))).toEqual({
    status: "unlisted",
  });
  expect(await switchWaitlistAction(START, form({ on: "true" }))).toEqual({ status: "switched" });
  expect(api.switchWaitlist).toHaveBeenCalledWith("tok", ID, true);
  expect(next.refresh).toHaveBeenCalledTimes(4);
});

describe("a refusal", () => {
  it.each([
    ["not_found", "gone", 1],
    ["waitlist_off", "waitlist_off", 1],
    ["paused", "paused", 1],
    // The form stays as it is.
    ["limit", "limit", 0],
    ["unavailable", "unavailable", 0],
  ])("%s is %s, and reads the page again %i times", async (status, expected, times) => {
    api.addToWaitlist.mockResolvedValue({ status });
    expect(await addToWaitlistAction(START, form(ADD))).toEqual({ status: expected });
    expect(next.refresh).toHaveBeenCalledTimes(times);
  });

  it("with no session goes to sign-in and back to the list", async () => {
    api.removeFromWaitlist.mockResolvedValue({ status: "unauthenticated" });
    const target = await redirectTarget(() =>
      removeFromWaitlistAction(START, form({ waitlist_id: ROW })),
    );
    expect(decodeURIComponent(target!)).toContain(`/businesses/${ID}/diary/waitlist`);
  });
});
