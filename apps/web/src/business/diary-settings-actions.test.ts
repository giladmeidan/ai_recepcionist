// The booking settings' server actions (T350): what is written when a template is applied, that nothing is written
// when the settings changed since the review, what a partly saved apply says, and the form's own save.
import { beforeEach, describe, expect, it, vi } from "vitest";
import file from "../../../../packages/domain-schemas/booking-templates.v1.json";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  readDiarySettings: vi.fn(),
  readBookingTemplates: vi.fn(),
  saveDiaryRules: vi.fn(),
}));
vi.mock("../api/diary", () => api);
const brain = vi.hoisted(() => ({ readBrain: vi.fn(), saveBrain: vi.fn() }));
vi.mock("../api/brain", () => brain);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import { AuthUnavailableError } from "../auth/session";
import { rulesOf, type Rules, type Template } from "./diary-settings";
import { applyTemplateAction, saveRulesAction } from "./diary-settings-actions";

const CUT = "11111111-1111-4111-8111-111111111111";
const DYE = "22222222-2222-4222-8222-222222222222";
const START = { status: "idle" } as const;
const templates = file.templates.map((template) => ({
  ...template,
  rules: { ...template.rules, template: null },
})) as unknown as Template[];
const DEFAULTS: Rules = {
  template: null,
  min_notice_minutes: 120,
  horizon_days: 30,
  gap_minutes: 0,
  step_minutes: 15,
  cancel_until_minutes: 1440,
  customer_picks_staff: true,
  approval: "never",
  questions: [],
};
const HAIR: Rules = { ...rulesOf(templates[0]!.rules), template: "hair_salon" };
const service = (id: string, name: string, duration: number | null) => ({
  id,
  name,
  description: "עם שטיפה",
  price_kind: "from",
  price_amount: "120.00",
  duration_minutes: duration,
  created_at: "2027-01-01T00:00:00Z",
  updated_at: "2027-01-01T00:00:00Z",
});

const form = (fields: Record<string, string> = {}, many: [string, string][] = []) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "en", business: ID, ...fields })) {
    data.set(name, value);
  }
  for (const [name, value] of many) data.append(name, value);
  return data;
};
const apply = (seen: Rules, over: Record<string, string> = {}) =>
  applyTemplateAction(START, form({ template: "hair_salon", seen: JSON.stringify(seen), ...over }));
const stored = (rules: Rules) =>
  api.readDiarySettings.mockResolvedValue({ status: "ok", settings: { ...rules, mode: "own" } });
const services = (...list: ReturnType<typeof service>[]) =>
  brain.readBrain.mockResolvedValue({ status: "ok", brain: { services: list } });
const writes = () => api.saveDiaryRules.mock.calls.length + brain.saveBrain.mock.calls.length;

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.readBookingTemplates.mockResolvedValue({ status: "ok", templates, defaults: DEFAULTS });
  api.saveDiaryRules.mockResolvedValue({ status: "ok" });
  brain.saveBrain.mockResolvedValue({ status: "ok" });
  stored(DEFAULTS);
  services(service(CUT, "תספורת אישה", null), service(DYE, "צבע שורש", null));
});

describe("applying a template", () => {
  it("saves the rules, then each length with the service as it is, and says what changed", async () => {
    const state = await apply(DEFAULTS, { [`length-${CUT}`]: "60", [`length-${DYE}`]: "95" });
    expect(api.saveDiaryRules).toHaveBeenCalledWith("tok", ID, HAIR);
    expect(brain.saveBrain).toHaveBeenNthCalledWith(1, "tok", ID, {
      method: "PUT",
      list: "services",
      entryId: CUT,
      body: {
        name: "תספורת אישה",
        description: "עם שטיפה",
        price_kind: "from",
        price_amount: "120.00",
        duration_minutes: 60,
      },
    });
    expect(state).toEqual({
      status: "applied",
      template: "hair_salon",
      changes: [{ key: "questions", from: [], to: ["מה אורך השיער?"] }],
      saved: [
        { name: "תספורת אישה", minutes: 60 },
        { name: "צבע שורש", minutes: 95 },
      ],
      failed: [],
      skipped: [],
    });
    expect(next.refresh).toHaveBeenCalled();
  });

  it("saves nothing when the settings changed since the review", async () => {
    stored({ ...DEFAULTS, gap_minutes: 5 });
    expect(await apply(DEFAULTS, { [`length-${CUT}`]: "60" })).toEqual({ status: "changed" });
    expect(writes()).toBe(0);
    expect(next.refresh).toHaveBeenCalled();
  });

  it("writes nothing when the same template is applied again", async () => {
    stored(HAIR);
    services(service(CUT, "תספורת אישה", 60));
    expect(await apply(HAIR)).toMatchObject({ status: "applied", changes: [], saved: [] });
    expect(writes()).toBe(0);
  });

  it("leaves a length that exists by now, and says so", async () => {
    services(service(CUT, "תספורת אישה", 45), service(DYE, "צבע שורש", null));
    const state = await apply(DEFAULTS, { [`length-${CUT}`]: "60" });
    expect(brain.saveBrain).not.toHaveBeenCalled();
    expect(state).toMatchObject({ saved: [], skipped: ["תספורת אישה"] });
  });

  it("names a treatment deleted since the review as one whose length was not saved", async () => {
    services(service(DYE, "צבע שורש", null));
    const state = await apply(DEFAULTS, {
      [`length-${CUT}`]: "60",
      [`name-${CUT}`]: "תספורת אישה",
      [`length-${DYE}`]: "90",
      [`name-${DYE}`]: "צבע שורש",
    });
    expect(brain.saveBrain).toHaveBeenCalledTimes(1);
    expect(state).toMatchObject({
      saved: [{ name: "צבע שורש", minutes: 90 }],
      failed: [{ name: "תספורת אישה", why: "gone" }],
    });
  });

  it("says exactly what was saved when one length is refused", async () => {
    brain.saveBrain
      .mockResolvedValueOnce({ status: "error", tooMany: true })
      .mockResolvedValueOnce({ status: "ok" });
    const state = await apply(DEFAULTS, { [`length-${CUT}`]: "60", [`length-${DYE}`]: "90" });
    expect(state).toMatchObject({
      status: "applied",
      saved: [{ name: "צבע שורש", minutes: 90 }],
      failed: [{ name: "תספורת אישה", why: "too_many" }],
    });
  });

  it.each([
    [{ status: "forbidden" }, "forbidden"],
    [{ status: "too_many" }, "too_many"],
    [{ status: "unavailable" }, "unavailable"],
    [{ status: "invalid", fields: ["gap_minutes"] }, "error"],
  ])("writes no length when the rules are not saved (%o)", async (answer, status) => {
    api.saveDiaryRules.mockResolvedValue(answer);
    expect(await apply(DEFAULTS, { [`length-${CUT}`]: "60" })).toEqual({ status });
    expect(brain.saveBrain).not.toHaveBeenCalled();
  });

  it("writes nothing for a length that is no length, or with a read that fails", async () => {
    expect(await apply(DEFAULTS, { [`length-${CUT}`]: "0" })).toEqual({ status: "error" });
    brain.readBrain.mockResolvedValue({ status: "error" });
    expect(await apply(DEFAULTS, { [`length-${CUT}`]: "60" })).toEqual({ status: "error" });
    expect(writes()).toBe(0);
  });
});

describe("saving the form", () => {
  const typed = (over: Record<string, string> = {}) =>
    form(
      {
        template: "hair_salon",
        approval: "never",
        notice: "3",
        days: "30",
        gap: "0",
        step: "15",
        cancel: "24",
        ...over,
      },
      [
        ["question", "מה אורך השיער?"],
        ["question", ""],
      ],
    );

  it("sends every rule, hours as minutes, and an unticked switch as off", async () => {
    expect(await saveRulesAction(START, typed())).toEqual({ status: "saved" });
    expect(api.saveDiaryRules).toHaveBeenCalledWith("tok", ID, {
      ...HAIR,
      min_notice_minutes: 180,
      customer_picks_staff: false,
    });
    expect(next.refresh).toHaveBeenCalled();
  });

  it("gives back the places the API refused", async () => {
    api.saveDiaryRules.mockResolvedValue({ status: "invalid", fields: ["horizon_days"] });
    expect(await saveRulesAction(START, typed({ days: "500" }))).toEqual({
      status: "invalid",
      fields: ["horizon_days"],
    });
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("sends a viewer whose session ended to sign-in, and says when sign-in is down", async () => {
    api.saveDiaryRules.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => saveRulesAction(START, typed()))).toContain("/sign-in");
    session.requireUser.mockRejectedValue(new AuthUnavailableError());
    expect(await saveRulesAction(START, typed())).toEqual({ status: "unavailable" });
  });
});
