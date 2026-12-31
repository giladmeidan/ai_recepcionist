import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";
import { DEFAULTS } from "./receptionist-configuration";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const brain = vi.hoisted(() => ({
  readBrain: vi.fn(),
  saveBrain: vi.fn(),
  readLiveVersion: vi.fn(),
}));
vi.mock("../api/brain", () => brain);
const api = vi.hoisted(() => ({
  readDiaryMode: vi.fn(),
  readWhatsapp: vi.fn(),
  readPublishView: vi.fn(),
}));
vi.mock("../api/diary", () => ({ readDiaryMode: api.readDiaryMode, readAppointments: vi.fn() }));
vi.mock("../api/whatsapp", () => ({ readWhatsapp: api.readWhatsapp }));
vi.mock("../api/snapshots", () => ({ readPublishView: api.readPublishView }));

import { AuthUnavailableError } from "../auth/session";
import { answerBookingAction, readGoLiveAction } from "./go-live-actions";

const form = (fields: Record<string, string> = {}) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "he", business: ID, ...fields })) {
    data.set(name, value);
  }
  return data;
};

beforeEach(() => {
  for (const mock of [...Object.values(brain), ...Object.values(api)]) mock.mockReset();
  session.requireUser.mockReset();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  brain.readBrain.mockResolvedValue({
    status: "ok",
    brain: { configuration: null, calendar: "google" },
  });
  brain.saveBrain.mockResolvedValue({ status: "ok" });
  api.readDiaryMode.mockResolvedValue({ status: "ok", mode: "google" });
  api.readWhatsapp.mockResolvedValue({
    status: "ok",
    view: { whatsapp: { status: "connected" }, simulator: false },
  });
  api.readPublishView.mockResolvedValue({ status: "ok", view: { live: null, gates: [] } });
});

describe("answerBookingAction", () => {
  it.each([
    ["yes", true],
    ["no", false],
  ])("%s saves the settings' switch over the defaults", async (book, stored) => {
    expect(await answerBookingAction(form({ book }))).toEqual({ status: "saved" });
    expect(brain.saveBrain.mock.calls).toEqual([
      ["tok", ID, { method: "PUT", section: "configuration", body: { ...DEFAULTS, book: stored } }],
    ]);
  });

  it("never replaces what was chosen meanwhile", async () => {
    const configuration = { ...DEFAULTS, capture_lead: true };
    brain.readBrain.mockResolvedValue({ status: "ok", brain: { configuration } });
    expect(await answerBookingAction(form({ book: "yes" }))).toEqual({ status: "saved" });
    expect(brain.saveBrain).not.toHaveBeenCalled();
  });

  it.each([
    [form(), "error"],
    [form({ book: "maybe" }), "error"],
    [form({ book: "yes", business: "x" }), "error"],
  ])("an answer or an id that is not one writes nothing (%#)", async (data, status) => {
    expect(await answerBookingAction(data)).toEqual({ status });
    expect(brain.saveBrain).not.toHaveBeenCalled();
  });

  it("with the Brain unread it writes nothing", async () => {
    brain.readBrain.mockResolvedValue({ status: "error" });
    expect(await answerBookingAction(form({ book: "yes" }))).toEqual({ status: "unavailable" });
    expect(brain.saveBrain).not.toHaveBeenCalled();
  });

  it.each([
    ["forbidden", "forbidden"],
    ["unavailable", "unavailable"],
    ["invalid", "error"],
    ["not_found", "error"],
  ])("the API answers %s: %s", async (answer, status) => {
    brain.saveBrain.mockResolvedValue({ status: answer });
    expect(await answerBookingAction(form({ book: "no" }))).toEqual({ status });
  });

  it.each(["readBrain", "saveBrain"] as const)(
    "signed out at %s: to sign-in, and back to the setup",
    async (call) => {
      brain[call].mockResolvedValue({ status: "unauthenticated" });
      expect(await redirectTarget(() => answerBookingAction(form({ book: "yes" })))).toBe(
        `/sign-in?next=%2Fbusinesses%2F${ID}%2Fsetup`,
      );
    },
  );

  it("signed out on סקירה: back to סקירה", async () => {
    brain.readBrain.mockResolvedValue({ status: "unauthenticated" });
    const asked = form({ book: "yes", on: "overview" });
    expect(await redirectTarget(() => answerBookingAction(asked))).toBe(
      `/sign-in?next=%2Fbusinesses%2F${ID}`,
    );
  });

  it("Auth down is not a sign-out", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    expect(await answerBookingAction(form({ book: "yes" }))).toEqual({ status: "unavailable" });
    expect(await readGoLiveAction(form())).toEqual({ status: "unavailable" });
  });
});

describe("readGoLiveAction", () => {
  it("reads what the checklist is drawn from", async () => {
    expect(await readGoLiveAction(form())).toEqual({
      status: "ok",
      data: {
        published: false,
        setup: "ready",
        gates: [],
        whatsapp: "connected",
        calendar: "google",
        booking: "undecided",
      },
    });
    api.readPublishView.mockResolvedValue({
      status: "ok",
      view: { live: { version: 4, published_at: "x" }, gates: [] },
    });
    expect(await readGoLiveAction(form())).toMatchObject({ data: { published: { version: 4 } } });
  });

  it.each([
    [api.readPublishView, { published: null, gates: null }],
    [api.readWhatsapp, { whatsapp: null }],
    [api.readDiaryMode, { calendar: null }],
    [brain.readBrain, { calendar: null, booking: null }],
  ])("one read that fails is a null, and the rest stays (%#)", async (read, missing) => {
    read.mockResolvedValue({ status: "error" });
    const result = await readGoLiveAction(form());
    expect(result).toMatchObject({ status: "ok", data: missing });
    const nulls = Object.values((result as { data: object }).data).filter((one) => one === null);
    expect(nulls).toHaveLength(Object.keys(missing).length);
  });
});
