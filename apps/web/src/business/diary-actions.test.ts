// The staff screen's server actions (T348): what is sent to the API, and what each answer is said as.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  readDiaryStaff: vi.fn(),
  readAppointments: vi.fn(),
  saveDiaryStaff: vi.fn(),
  addTimeOff: vi.fn(),
  removeTimeOff: vi.fn(),
  setDiaryMode: vi.fn(),
}));
vi.mock("../api/diary", () => api);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import { AuthUnavailableError } from "../auth/session";
import {
  addTimeOffAction,
  removeTimeOffAction,
  reviewTimeOffAction,
  saveStaffAction,
  setDiaryModeAction,
  setStaffActiveAction,
} from "./diary-actions";

const PERSON = "44444444-4444-4444-8444-444444444444";
const OTHER = "55555555-5555-4555-8555-555555555555";
const CUT = "11111111-1111-4111-8111-111111111111";
const START = { status: "idle" } as const;
const RANGE = { starts_at: "2027-01-09T22:00:00.000Z", ends_at: "2027-01-10T22:00:00.000Z" };

const form = (fields: Record<string, string> = {}) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "en", business: ID, ...fields })) {
    data.set(name, value);
  }
  return data;
};
const person = {
  id: PERSON,
  name: "נועה",
  is_active: true,
  employee_id: null,
  service_ids: [CUT],
  hours: [{ weekday: 0, starts_at: "09:00", ends_at: "16:00" }],
  upcoming_appointments: 2,
};
const appointment = (over: Record<string, unknown> = {}) => ({
  id: "a",
  staff_id: PERSON,
  service_id: CUT,
  service_name: "תספורת",
  starts_at: "2027-01-10T08:00:00Z",
  ends_at: "2027-01-10T08:30:00Z",
  customer_name: "דנה",
  phone: "+972500000000",
  status: "booked",
  ...over,
});

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
});

describe("saving a person", () => {
  const fields = {
    name: "נועה",
    service: CUT,
    "on-0": "on",
    "from-0": "09:00",
    "to-0": "16:00",
  };
  const request = {
    name: "נועה",
    is_active: true,
    employee_id: null,
    service_ids: [CUT],
    hours: person.hours,
  };

  it("adds a new one, and draws the page again", async () => {
    api.saveDiaryStaff.mockResolvedValue({ status: "ok", person });
    expect(await saveStaffAction(START, form(fields))).toEqual({
      status: "saved",
      staffId: PERSON,
    });
    expect(api.saveDiaryStaff).toHaveBeenCalledWith("tok", ID, null, request);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it("replaces one, keeping the link to the Brain's employee and the state as stored now", async () => {
    // The page was drawn while the person was active: the form has no say in either.
    api.readDiaryStaff.mockResolvedValue({
      status: "ok",
      staff: [{ ...person, is_active: false, employee_id: OTHER }],
    });
    api.saveDiaryStaff.mockResolvedValue({ status: "ok", person });
    await saveStaffAction(START, form({ ...fields, staff_id: PERSON, is_active: "true" }));
    expect(api.saveDiaryStaff).toHaveBeenCalledWith("tok", ID, PERSON, {
      ...request,
      is_active: false,
      employee_id: OTHER,
    });
  });

  it("sends no edit of a person who is not there, or of a list that cannot be read", async () => {
    const data = form({ ...fields, staff_id: PERSON });
    api.readDiaryStaff.mockResolvedValue({ status: "ok", staff: [] });
    expect(await saveStaffAction(START, data)).toEqual({ status: "gone" });
    api.readDiaryStaff.mockResolvedValue({ status: "error" });
    expect(await saveStaffAction(START, data)).toEqual({ status: "unavailable" });
    expect(api.saveDiaryStaff).not.toHaveBeenCalled();
  });

  it("draws the treatments again when one that was ticked is gone", async () => {
    api.saveDiaryStaff.mockResolvedValue({ status: "invalid", fields: ["service_ids"] });
    expect(await saveStaffAction(START, form(fields))).toEqual({
      status: "invalid",
      fields: ["service_ids"],
    });
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it.each([
    [
      { status: "invalid", fields: ["name"] },
      { status: "invalid", fields: ["name"] },
    ],
    [{ status: "limit" }, { status: "limit" }],
    [{ status: "too_many" }, { status: "too_many" }],
    [{ status: "forbidden" }, { status: "forbidden" }],
    [{ status: "unavailable" }, { status: "unavailable" }],
    [{ status: "error" }, { status: "error" }],
  ])("says %j, and does not draw the page again", async (answer, state) => {
    api.saveDiaryStaff.mockResolvedValue(answer);
    expect(await saveStaffAction(START, form(fields))).toEqual(state);
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("draws the page again for a person who is gone", async () => {
    api.saveDiaryStaff.mockResolvedValue({ status: "not_found" });
    expect(await saveStaffAction(START, form(fields))).toEqual({ status: "gone" });
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it("goes to sign-in when the API refuses the token, and back to the staff page", async () => {
    api.saveDiaryStaff.mockResolvedValue({ status: "unauthenticated" });
    const target = await redirectTarget(() => saveStaffAction(START, form(fields)));
    expect(target).toContain(encodeURIComponent(`/businesses/${ID}/diary/staff`));
  });

  it("says unavailable, and sends nothing, when Auth is down", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    expect(await saveStaffAction(START, form(fields))).toEqual({ status: "unavailable" });
    expect(api.saveDiaryStaff).not.toHaveBeenCalled();
  });
});

describe("making a person inactive or active again", () => {
  it("sends the person as stored, with only the state changed", async () => {
    api.readDiaryStaff.mockResolvedValue({ status: "ok", staff: [person] });
    api.saveDiaryStaff.mockResolvedValue({ status: "ok", person });
    expect(
      await setStaffActiveAction(START, form({ staff_id: PERSON, is_active: "false" })),
    ).toEqual({ status: "saved", staffId: PERSON });
    expect(api.saveDiaryStaff).toHaveBeenCalledWith("tok", ID, PERSON, {
      name: person.name,
      is_active: false,
      employee_id: null,
      service_ids: [CUT],
      hours: person.hours,
    });
  });

  it("sends nothing for a person who is not there, or a list that cannot be read", async () => {
    api.readDiaryStaff.mockResolvedValue({ status: "ok", staff: [] });
    const data = form({ staff_id: PERSON, is_active: "false" });
    expect(await setStaffActiveAction(START, data)).toEqual({ status: "gone" });
    api.readDiaryStaff.mockResolvedValue({ status: "error" });
    expect(await setStaffActiveAction(START, data)).toEqual({ status: "unavailable" });
    expect(api.saveDiaryStaff).not.toHaveBeenCalled();
  });
});

describe("the review of a time off", () => {
  beforeEach(() => {
    api.readAppointments.mockResolvedValue({
      status: "ok",
      entries: [
        appointment(),
        appointment({ id: "b", staff_id: OTHER }),
        appointment({ id: "c", status: "cancelled" }),
        appointment({ id: "d", status: "no_show" }),
      ],
    });
  });
  const ids = async (staff: string) => {
    const state = await reviewTimeOffAction(START, form({ ...RANGE, staff_id: staff }));
    return state.status === "review" ? state.appointments.map((a) => a.id) : state;
  };

  it("answers with whom and when it looked at, for the screen to say and save", async () => {
    expect(await reviewTimeOffAction(START, form({ ...RANGE, staff_id: PERSON }))).toMatchObject({
      asked: { staffId: PERSON, startsAt: RANGE.starts_at, endsAt: RANGE.ends_at },
    });
    expect(await reviewTimeOffAction(START, form({ ...RANGE, staff_id: "" }))).toMatchObject({
      asked: { staffId: null },
    });
  });

  it("lists the booked ones of the person, or of everyone, and no phone", async () => {
    expect(await ids(PERSON)).toEqual(["a"]);
    expect(await ids("")).toEqual(["a", "b"]);
    const state = await reviewTimeOffAction(START, form({ ...RANGE, staff_id: PERSON }));
    expect(JSON.stringify(state)).not.toContain("+972");
    expect(api.readAppointments).toHaveBeenCalledWith(
      "tok",
      ID,
      new Date(RANGE.starts_at),
      new Date(RANGE.ends_at),
    );
    expect(api.addTimeOff).not.toHaveBeenCalled();
  });

  it("is unavailable when the appointments cannot be read, and saves nothing", async () => {
    api.readAppointments.mockResolvedValue({ status: "error" });
    expect(await ids("")).toEqual({ status: "unavailable" });
  });

  it.each([
    [{ starts_at: "", ends_at: RANGE.ends_at }],
    [{ starts_at: RANGE.ends_at, ends_at: RANGE.starts_at }],
    [{ starts_at: "2027-01-01T00:00:00Z", ends_at: "2029-01-01T00:00:00Z" }],
  ])("reads nothing for a range that is none: %j", async (range) => {
    expect(await reviewTimeOffAction(START, form(range))).toEqual({ status: "error" });
    expect(api.readAppointments).not.toHaveBeenCalled();
  });
});

describe("adding and removing a time off", () => {
  it("saves for a person or for everyone, and says the API's own affected list", async () => {
    api.addTimeOff.mockResolvedValue({
      status: "ok",
      added: { time_off: { id: OTHER }, affected: [appointment()] },
    });
    const state = await addTimeOffAction(START, form({ ...RANGE, staff_id: "" }));
    expect(api.addTimeOff).toHaveBeenCalledWith("tok", ID, { staff_id: null, ...RANGE });
    expect(state).toEqual({
      status: "added",
      affected: [
        {
          id: "a",
          staffId: PERSON,
          serviceName: "תספורת",
          startsAt: "2027-01-10T08:00:00Z",
          customerName: "דנה",
        },
      ],
    });
    expect(next.refresh).toHaveBeenCalledTimes(1);
    await addTimeOffAction(START, form({ ...RANGE, staff_id: PERSON }));
    expect(api.addTimeOff).toHaveBeenLastCalledWith("tok", ID, { staff_id: PERSON, ...RANGE });
  });

  it("says a time off that has ended as a refused date, and draws the page's day again", async () => {
    api.addTimeOff.mockResolvedValue({ status: "invalid", fields: ["ends_at"] });
    expect(await addTimeOffAction(START, form(RANGE))).toEqual({
      status: "invalid",
      fields: ["ends_at"],
    });
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it("removes one; one that is already gone says so and draws the page again", async () => {
    api.removeTimeOff.mockResolvedValue({ status: "ok" });
    const data = form({ time_off_id: OTHER });
    expect(await removeTimeOffAction(START, data)).toEqual({ status: "removed" });
    expect(api.removeTimeOff).toHaveBeenCalledWith("tok", ID, OTHER);
    api.removeTimeOff.mockResolvedValue({ status: "not_found" });
    expect(await removeTimeOffAction(START, data)).toEqual({ status: "gone" });
    expect(next.refresh).toHaveBeenCalledTimes(2);
  });
});

describe("the switch", () => {
  it("switches and draws the page and its sidebar again", async () => {
    api.setDiaryMode.mockResolvedValue({ status: "ok" });
    expect(await setDiaryModeAction(START, form({ mode: "own" }))).toEqual({
      status: "switched",
      mode: "own",
    });
    expect(api.setDiaryMode).toHaveBeenCalledWith("tok", ID, "own");
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it("says the API's refusal, and sends nothing for a mode that is none", async () => {
    api.setDiaryMode.mockResolvedValue({ status: "mode_refused" });
    expect(await setDiaryModeAction(START, form({ mode: "own" }))).toEqual({
      status: "mode_refused",
    });
    expect(await setDiaryModeAction(START, form({ mode: "odd" }))).toEqual({ status: "error" });
    expect(api.setDiaryMode).toHaveBeenCalledTimes(1);
  });
});
