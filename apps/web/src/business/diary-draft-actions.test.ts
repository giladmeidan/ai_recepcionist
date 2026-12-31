// The draft's server actions (T351): the template a press sends, the lengths written after a confirm and named when
// they fail, and what each refusal says.
import { beforeEach, describe, expect, it, vi } from "vitest";
import file from "../../../../packages/domain-schemas/booking-templates.v1.json";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  makeDraft: vi.fn(),
  confirmDraft: vi.fn(),
  answerDraftItem: vi.fn(),
  setDraftPerson: vi.fn(),
  declineDraft: vi.fn(),
  discardDraft: vi.fn(),
  readDraftStatus: vi.fn(),
}));
vi.mock("../api/diary-draft", () => api);
vi.mock("../api/diary", () => ({ readBookingTemplates: vi.fn(async () => TEMPLATES) }));
vi.mock("../api/businesses", () => ({
  getBusiness: vi.fn(async () => ({ status: "ok", business: { category: "hair_salon" } })),
}));
const brain = vi.hoisted(() => ({ readBrain: vi.fn(), saveBrain: vi.fn() }));
vi.mock("../api/brain", () => brain);
vi.mock("next/cache", () => ({ refresh: vi.fn() }));

import {
  answerDraftAction,
  confirmDraftAction,
  declineDraftAction,
  makeDraftAction,
  setDraftPersonAction,
} from "./diary-draft-actions";

const TEMPLATES = { status: "ok", templates: file.templates, defaults: {} };
const CUT = "11111111-1111-4111-8111-111111111111";
const DYE = "22222222-2222-4222-8222-222222222222";
const START = { status: "idle" } as const;
const service = (id: string, name: string, duration: number | null) => ({
  id,
  name,
  description: null,
  price_kind: null,
  price_amount: null,
  duration_minutes: duration,
});
const form = (fields: Record<string, string> = {}) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "he", business: ID, ...fields })) {
    data.set(name, value);
  }
  return data;
};
const confirmed = (over: object = {}) => ({
  status: "ok",
  value: {
    added: [{ employee_id: CUT, name: "נועה" }],
    already_there: [],
    rules_changed: ["cancel_until_minutes"],
    lengths: [
      { service_id: CUT, minutes: 60 },
      { service_id: DYE, minutes: 90 },
    ],
    ...over,
  },
});

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  brain.readBrain.mockResolvedValue({
    status: "ok",
    brain: {
      services: [service(CUT, "תספורת אישה", null), service(DYE, "צבע שורש", null)],
    },
  });
  brain.saveBrain.mockResolvedValue({ status: "ok" });
});

describe("the draft's actions", () => {
  it("makes the draft with the category's template and its lengths", async () => {
    api.makeDraft.mockResolvedValue({ status: "ok", value: {} });
    await expect(makeDraftAction(START, form())).resolves.toEqual({ status: "made" });
    expect(api.makeDraft).toHaveBeenCalledWith("tok", ID, {
      template: "hair_salon",
      lengths: [
        { service_id: CUT, minutes: 60 },
        { service_id: DYE, minutes: 90 },
      ],
    });
  });

  it("writes the lengths after the confirm, and names the one that failed", async () => {
    api.confirmDraft.mockResolvedValue(confirmed());
    brain.saveBrain
      .mockResolvedValueOnce({ status: "ok" })
      .mockResolvedValueOnce({ status: "unavailable" });
    await expect(confirmDraftAction(START, form())).resolves.toEqual({
      status: "confirmed",
      result: {
        added: ["נועה"],
        alreadyThere: [],
        rulesChanged: ["cancel_until_minutes"],
        saved: [{ name: "תספורת אישה", minutes: 60 }],
        failed: [{ name: "צבע שורש", why: "unavailable" }],
        skipped: [],
      },
    });
  });

  it("names every length when the Brain cannot be read after the confirm", async () => {
    api.confirmDraft.mockResolvedValue(confirmed());
    brain.readBrain.mockResolvedValue({ status: "error" });
    const state = await confirmDraftAction(
      START,
      form({ [`name-${CUT}`]: "תספורת אישה", [`name-${DYE}`]: "צבע שורש" }),
    );
    expect(state).toMatchObject({
      result: {
        saved: [],
        failed: [
          { name: "תספורת אישה", why: "unavailable" },
          { name: "צבע שורש", why: "unavailable" },
        ],
      },
    });
  });

  it("gives the open items of a refused confirm and writes no length", async () => {
    api.confirmDraft.mockResolvedValue({ status: "unchecked", items: ["cancel"] });
    await expect(confirmDraftAction(START, form())).resolves.toEqual({
      status: "unchecked",
      items: ["cancel"],
    });
    expect(brain.saveBrain).not.toHaveBeenCalled();
  });

  it("keeps a 422 for an item's answer, and has plain words for it elsewhere", async () => {
    const refused = { status: "invalid", fields: ["hours.0"] };
    api.answerDraftItem.mockResolvedValue(refused);
    api.setDraftPerson.mockResolvedValue(refused);
    const answer = form({ item: "cancel", answer: '{"minutes":60}' });
    await expect(answerDraftAction(START, answer)).resolves.toEqual(refused);
    const person = form({ employee_id: CUT, included: "false" });
    await expect(setDraftPersonAction(START, person)).resolves.toEqual({ status: "error" });
  });

  it.each(["forbidden", "too_many", "unavailable", "mode_refused", "limit"])(
    "says %s as it is",
    async (status) => {
      api.confirmDraft.mockResolvedValue({ status });
      await expect(confirmDraftAction(START, form())).resolves.toEqual({ status });
    },
  );

  it("says the 'no' was saved only when it was: an open draft stays, and is pointed at", async () => {
    api.declineDraft.mockResolvedValue({ status: "ok", value: true });
    const after = (state: string) => ({
      status: "ok",
      draft: { offer: false, allowed: true, state, draft: null },
    });
    api.readDraftStatus.mockResolvedValueOnce(after("declined"));
    await expect(declineDraftAction(START, form())).resolves.toEqual({ status: "declined" });
    for (const state of ["open", "confirmed"]) {
      api.readDraftStatus.mockResolvedValueOnce(after(state));
      await expect(declineDraftAction(START, form())).resolves.toEqual({ status: "drafted" });
    }
    api.readDraftStatus.mockResolvedValueOnce({ status: "unavailable" });
    await expect(declineDraftAction(START, form())).resolves.toEqual({ status: "unavailable" });
  });
});
