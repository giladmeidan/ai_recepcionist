// The diary's server actions (T349): what is sent for an add, a move, a cancel and a no-show, when the day is read
// again, and who is offered a free time.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  readAppointments: vi.fn(),
  readFreeTimes: vi.fn(),
  addAppointment: vi.fn(),
  moveAppointment: vi.fn(),
  cancelAppointment: vi.fn(),
  markNoShow: vi.fn(),
}));
vi.mock("../api/diary", () => api);
const gift = vi.hoisted(() => ({ pressGift: vi.fn() }));
vi.mock("../api/diary-gift", () => gift);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import { AuthUnavailableError } from "../auth/session";
import {
  addAppointmentAction,
  cancelAppointmentAction,
  freeTimesAction,
  giftPressAction,
  moveAppointmentAction,
  noShowAction,
} from "./diary-appointment-actions";

const NOA = "44444444-4444-4444-8444-444444444444";
const MAYA = "55555555-5555-4555-8555-555555555555";
const CUT = "11111111-1111-4111-8111-111111111111";
const KEY = "66666666-6666-4666-8666-666666666666";
const APPOINTMENT = { id: KEY, staff_id: NOA };
const START = { status: "idle" } as const;
const AT = "2027-01-06T09:00:00+02:00";

const form = (fields: Record<string, string> = {}) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "en", business: ID, ...fields })) {
    data.set(name, value);
  }
  return data;
};
const ADD = {
  request_key: KEY,
  staff_id: NOA,
  service_id: CUT,
  starts_at: AT,
  customer_name: "דנה",
  phone: "050-0000000",
};

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.addAppointment.mockResolvedValue({ status: "ok", appointment: APPOINTMENT });
  api.moveAppointment.mockResolvedValue({ status: "ok", appointment: APPOINTMENT });
  api.cancelAppointment.mockResolvedValue({ status: "ok", appointment: APPOINTMENT });
  api.markNoShow.mockResolvedValue({ status: "ok", appointment: APPOINTMENT });
});

describe("the free times of a day", () => {
  const ASKED = {
    service_id: CUT,
    day: "2027-01-06",
    from: "2027-01-05T22:00:00.000Z",
    to: "2027-01-06T22:00:00.000Z",
  };
  const free = [
    { staff_id: NOA, starts: [AT] },
    { staff_id: MAYA, starts: [AT] },
  ];

  it("offers each with the one who has the fewest appointments that day", async () => {
    api.readFreeTimes.mockResolvedValue({ status: "ok", free });
    api.readAppointments.mockResolvedValue({
      status: "ok",
      entries: [{ staff_id: NOA, status: "booked" }],
    });
    expect(await freeTimesAction(START, form({ ...ASKED, staff_id: "" }))).toEqual({
      status: "times",
      times: [{ startsAt: AT, staffId: MAYA }],
    });
    expect(api.readFreeTimes).toHaveBeenCalledWith("tok", ID, {
      serviceId: CUT,
      day: "2027-01-06",
      staffId: null,
    });
    expect(api.readAppointments).toHaveBeenCalledWith(
      "tok",
      ID,
      new Date(ASKED.from),
      new Date(ASKED.to),
    );
  });

  it("asks for a move's times with its own time counted free, and leaves out where it stands", async () => {
    const starts = ["09:00", "09:30"].map((clock) => `2027-01-06T${clock}:00+02:00`);
    api.readFreeTimes.mockResolvedValue({ status: "ok", free: [{ staff_id: NOA, starts }] });
    // The same instant as the first start, written in another zone.
    const move = form({ ...ASKED, staff_id: NOA, moving: KEY, skip: "2027-01-06T07:00:00Z" });
    expect(await freeTimesAction(START, move)).toEqual({
      status: "times",
      times: [{ startsAt: starts[1], staffId: NOA }],
    });
    expect(api.readFreeTimes).toHaveBeenCalledWith("tok", ID, {
      serviceId: CUT,
      day: "2027-01-06",
      staffId: NOA,
      moving: KEY,
    });
  });

  it("counts nothing for one person, and says a failed read", async () => {
    api.readFreeTimes.mockResolvedValue({ status: "ok", free: [free[0]] });
    expect(await freeTimesAction(START, form({ ...ASKED, staff_id: NOA }))).toMatchObject({
      status: "times",
    });
    expect(api.readAppointments).not.toHaveBeenCalled();
    api.readFreeTimes.mockResolvedValue({ status: "error" });
    expect(await freeTimesAction(START, form({ ...ASKED, staff_id: NOA }))).toEqual({
      status: "unavailable",
    });
    api.readFreeTimes.mockResolvedValue({ status: "not_found" });
    expect(await freeTimesAction(START, form({ ...ASKED, staff_id: NOA }))).toEqual({
      status: "gone",
    });
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });
});

describe("the changes", () => {
  it("adds with the form's own key and reads the day again", async () => {
    expect(await addAppointmentAction(START, form(ADD))).toEqual({
      status: "added",
      appointment: APPOINTMENT,
    });
    expect(api.addAppointment).toHaveBeenCalledWith("tok", ID, { ...ADD, outside_rules: false });
    expect(next.refresh).toHaveBeenCalled();
  });

  // T394: saved from a row of the waiting list. The request it names ends with it, or nothing is made.
  it("names the waiting request it is saved from, and says when that one is gone", async () => {
    const waitlist_id = CUT;
    await addAppointmentAction(START, form({ ...ADD, waitlist_id }));
    expect(api.addAppointment.mock.calls[0]![2]).toMatchObject({ waitlist_id });
    const move = { appointment_id: KEY, staff_id: NOA, starts_at: AT, waitlist_id };
    await moveAppointmentAction(START, form(move));
    expect(api.moveAppointment.mock.calls[0]![3]).toMatchObject({ waitlist_id });
    expect(session.requireUser).toHaveBeenLastCalledWith("en", `/businesses/${ID}/diary/waitlist`);
    next.refresh.mockClear();
    api.addAppointment.mockResolvedValue({ status: "waitlist_gone" });
    expect(await addAppointmentAction(START, form({ ...ADD, waitlist_id }))).toEqual({
      status: "waitlist_gone",
    });
    expect(next.refresh).toHaveBeenCalledOnce();
  });

  it("moves, cancels, marks and unmarks", async () => {
    const one = { appointment_id: KEY };
    expect(
      await moveAppointmentAction(START, form({ ...one, staff_id: MAYA, starts_at: AT })),
    ).toMatchObject({ status: "moved" });
    expect(api.moveAppointment).toHaveBeenCalledWith("tok", ID, KEY, {
      staff_id: MAYA,
      starts_at: AT,
      outside_rules: false,
    });
    expect(await cancelAppointmentAction(START, form(one))).toMatchObject({
      status: "cancel_done",
    });
    for (const noShow of [true, false]) {
      expect(await noShowAction(START, form({ ...one, no_show: String(noShow) }))).toMatchObject({
        status: "marked",
      });
      expect(api.markNoShow).toHaveBeenLastCalledWith("tok", ID, KEY, noShow);
    }
  });

  // The time was booked again while the mark held it: there is no other time to choose here.
  it("says that a no-show mark stays when its time was booked again", async () => {
    api.markNoShow.mockResolvedValue({ status: "time_taken" });
    const one = { appointment_id: KEY };
    expect(await noShowAction(START, form({ ...one, no_show: "false" }))).toEqual({
      status: "mark_kept",
    });
    expect(next.refresh).toHaveBeenCalled();
  });

  // A lost answer is not read again here: the form stays as it is, and closing it reads the day.
  it.each([
    ["time_taken", true],
    ["time_not_free", true],
    ["was_cancelled", true],
    ["diary_off", true],
    ["key_used", true],
    ["unavailable", false],
    ["too_many", false],
    ["forbidden", false],
  ])("says %s (the day read again: %s)", async (status, read) => {
    api.moveAppointment.mockResolvedValue({ status });
    expect(
      await moveAppointmentAction(
        START,
        form({ appointment_id: KEY, starts_at: AT, staff_id: NOA }),
      ),
    ).toEqual({ status });
    expect(next.refresh).toHaveBeenCalledTimes(read ? 1 : 0);
  });

  it("names the refused field, and calls what is gone gone", async () => {
    api.addAppointment.mockResolvedValue({ status: "invalid", fields: ["phone"] });
    expect(await addAppointmentAction(START, form(ADD))).toEqual({
      status: "invalid",
      fields: ["phone"],
    });
    api.addAppointment.mockResolvedValue({ status: "not_found" });
    expect(await addAppointmentAction(START, form(ADD))).toEqual({ status: "gone" });
  });

  it("sends nothing for a forged id, and nothing while sign-in is down", async () => {
    expect(await cancelAppointmentAction(START, form({ appointment_id: "x" }))).toEqual({
      status: "error",
    });
    session.requireUser.mockRejectedValue(new AuthUnavailableError());
    expect(await addAppointmentAction(START, form(ADD))).toEqual({ status: "unavailable" });
    expect(api.addAppointment).not.toHaveBeenCalled();
    expect(api.cancelAppointment).not.toHaveBeenCalled();
  });

  it("goes to sign-in when the token is refused", async () => {
    api.cancelAppointment.mockResolvedValue({ status: "unauthenticated" });
    const target = await redirectTarget(() =>
      cancelAppointmentAction(START, form({ appointment_id: KEY })),
    );
    expect(target).toContain("sign-in");
  });
});

describe("the gift's press (T373)", () => {
  const press = (given: string) => giftPressAction(START, form({ appointment_id: KEY, given }));

  beforeEach(() => gift.pressGift.mockResolvedValue({ status: "ok" }));

  it.each([
    ["true", true],
    ["false", false],
  ])("sends given=%s and reads the day again", async (sent, given) => {
    expect(await press(sent)).toEqual({ status: "gift_pressed", given });
    expect(gift.pressGift).toHaveBeenCalledWith("tok", ID, KEY, given);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it("sends nothing for a form that says neither, or names no appointment", async () => {
    expect(await press("maybe")).toEqual({ status: "error" });
    expect(await giftPressAction(START, form({ appointment_id: "x", given: "true" }))).toEqual({
      status: "error",
    });
    expect(gift.pressGift).not.toHaveBeenCalled();
  });

  it.each(["gift_off", "gift_not_due", "gift_not_started", "diary_off"])(
    "says %s and reads the day again",
    async (status) => {
      gift.pressGift.mockResolvedValue({ status });
      expect(await press("true")).toEqual({ status });
      expect(next.refresh).toHaveBeenCalledTimes(1);
    },
  );

  it("keeps the screen as it is after a lost answer", async () => {
    gift.pressGift.mockResolvedValue({ status: "unavailable" });
    expect(await press("true")).toEqual({ status: "unavailable" });
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("sends a dead session to sign-in, back to the diary", async () => {
    gift.pressGift.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => press("true"))).toContain(`%2Fbusinesses%2F${ID}%2Fdiary`);
  });
});
