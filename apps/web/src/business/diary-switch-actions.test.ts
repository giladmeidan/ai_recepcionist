// The server actions of the switch of diaries (T354): which list is read, what the browser is told (never a phone), and
// where each refusal goes.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID, OTHER_ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  readSwitchList: vi.fn(),
  pressSwitch: vi.fn(),
  readBack: vi.fn(),
  startBack: vi.fn(),
  copyBack: vi.fn(),
  finishBack: vi.fn(),
  stayOnOwn: vi.fn(),
  leaveOwn: vi.fn(),
}));
vi.mock("../api/diary-switch", () => api);
const diary = vi.hoisted(() => ({ readDiaryMode: vi.fn(), readDiaryStaff: vi.fn() }));
vi.mock("../api/diary", () => diary);
const draft = vi.hoisted(() => ({ readDraftStatus: vi.fn() }));
vi.mock("../api/diary-draft", () => draft);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import {
  copyBackAction,
  finishBackAction,
  leaveAction,
  loadSwitchAction,
  pressSwitchAction,
  startBackAction,
  stayAction,
} from "./diary-switch-actions";

const form = (fields: Record<string, string> = {}) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "en", business: ID, ...fields })) {
    data.set(name, value);
  }
  return data;
};
const ROW = { id: OTHER_ID, customer_name: "רותם לוי", phone: "+972501234567" };
const LIST = {
  fingerprint: "f",
  appointments: [ROW],
  events: [],
  removed: [ROW],
  cancelled_here: [ROW],
  gone: [ROW],
  not_read: [ROW],
};
const VIEW = { total: 3, conflicts: [] };
const PEOPLE = [{ id: "dana", name: "דנה" }];

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  diary.readDiaryMode.mockResolvedValue({ status: "ok", mode: "google", paused: false });
  diary.readDiaryStaff.mockResolvedValue({
    status: "ok",
    staff: [
      { id: "dana", name: "דנה", is_active: true },
      { id: "gone", name: "מאיה", is_active: false },
    ],
  });
  api.readSwitchList.mockResolvedValue({ status: "ok", value: LIST });
  api.readBack.mockResolvedValue({ status: "ok", value: VIEW });
});

describe("what stands now", () => {
  it("from Google: the list without phones, and the active people", async () => {
    const loaded = await loadSwitchAction(form());
    expect(loaded).toMatchObject({ status: "to_own", people: PEOPLE });
    expect(JSON.stringify(loaded)).not.toContain("972");
    expect(api.readBack).not.toHaveBeenCalled();
  });

  it("from our diary: the way back", async () => {
    diary.readDiaryMode.mockResolvedValue({ status: "ok", mode: "own", paused: true });
    expect(await loadSwitchAction(form())).toEqual({ status: "back", view: VIEW });
    expect(api.readSwitchList).not.toHaveBeenCalled();
  });

  it("says when the calendar in use or the team could not be read, and not that the list is empty", async () => {
    diary.readDiaryStaff.mockResolvedValue({ status: "error" });
    expect(await loadSwitchAction(form())).toEqual({ status: "error" });
    diary.readDiaryMode.mockResolvedValue({ status: "error" });
    expect(await loadSwitchAction(form())).toEqual({ status: "error" });
  });
});

describe("the press", () => {
  const PRESS = { fingerprint: "f", appointments: [], come_back: [], events: [] };

  it("sends what was chosen, and draws the page and its sidebar again when it moved", async () => {
    api.pressSwitch.mockResolvedValue({ status: "ok", changed: null });
    expect(await pressSwitchAction(form({ press: JSON.stringify(PRESS) }))).toEqual({
      status: "switched",
    });
    expect(api.pressSwitch).toHaveBeenCalledWith("tok", ID, PRESS);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it("gives the new list when something changed, with no phone in it", async () => {
    api.pressSwitch.mockResolvedValue({ status: "ok", changed: LIST });
    const answer = await pressSwitchAction(form({ press: "not json" }));
    expect(api.pressSwitch).toHaveBeenCalledWith("tok", ID, null);
    expect(answer).toMatchObject({ status: "changed", people: PEOPLE });
    expect(JSON.stringify(answer)).not.toContain("972");
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("names what is still to check in the draft", async () => {
    api.pressSwitch.mockResolvedValue({ status: "unchecked", items: ["cancel"] });
    draft.readDraftStatus.mockResolvedValue({ status: "error" });
    expect(await pressSwitchAction(form({ press: "{}" }))).toEqual({
      status: "unchecked",
      items: [],
    });
  });

  it("passes a refusal on as it is, and sends a signed-out owner to sign in and back here", async () => {
    const refused = { status: "refused", reason: "same_hour", ids: [OTHER_ID] };
    api.pressSwitch.mockResolvedValue(refused);
    expect(await pressSwitchAction(form({ press: "{}" }))).toEqual(refused);
    api.pressSwitch.mockResolvedValue({ status: "not_found" });
    expect(await pressSwitchAction(form({ press: "{}" }))).toEqual({ status: "gone" });
    api.pressSwitch.mockResolvedValue({ status: "unauthenticated" });
    const target = await redirectTarget(() => pressSwitchAction(form({ press: "{}" })));
    expect(target).toContain("/en/sign-in");
    expect(decodeURIComponent(target ?? "")).toContain(`/businesses/${ID}/diary/switch`);
  });
});

describe("the way back", () => {
  const CHOICES = [{ event_id: "e", version: "1", keep: "ours" }];

  it("starts, and copies from where the last batch ended with the owner's choices", async () => {
    api.startBack.mockResolvedValue({ status: "ok", value: VIEW });
    expect(await startBackAction(form())).toEqual({ status: "started", view: VIEW });
    const step = { after: null, total: 3, copied: 3, failed: [], conflicts: [] };
    api.copyBack.mockResolvedValue({ status: "ok", value: step });
    const choices = JSON.stringify(CHOICES);
    expect(await copyBackAction(form({ after: "", choices }))).toEqual({ status: "copied", step });
    await copyBackAction(form({ after: OTHER_ID, choices }));
    expect(api.copyBack.mock.calls.map((call) => call[2])).toEqual([
      { after: null, choices: CHOICES },
      { after: OTHER_ID, choices: CHOICES },
    ]);
  });

  it("changes only when the API says so", async () => {
    api.finishBack.mockResolvedValueOnce({ status: "ok", incomplete: VIEW });
    const said = { choices: JSON.stringify(CHOICES), removals: '["event"]' };
    expect(await finishBackAction(form(said))).toEqual({
      status: "incomplete",
      view: VIEW,
    });
    expect(next.refresh).not.toHaveBeenCalled();
    api.finishBack.mockResolvedValueOnce({ status: "ok", incomplete: null });
    expect(await finishBackAction(form())).toEqual({ status: "switched" });
    expect(api.finishBack.mock.calls.map((call) => call[2])).toEqual([
      { choices: CHOICES, removals: ["event"] },
      { choices: [], removals: [] },
    ]);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it("stays, and leaves without Google", async () => {
    const stay = { left: [], edited: [], unknown: [] };
    api.stayOnOwn.mockResolvedValue({ status: "ok", value: stay });
    expect(await stayAction(form())).toEqual({ status: "stayed", stay });
    api.leaveOwn.mockResolvedValue({ status: "ok", value: true });
    expect(await leaveAction(form())).toEqual({ status: "switched" });
    api.leaveOwn.mockResolvedValue({ status: "forbidden" });
    expect(await leaveAction(form())).toEqual({ status: "forbidden" });
  });
});
