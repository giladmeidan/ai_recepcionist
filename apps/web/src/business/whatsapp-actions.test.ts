// The three server actions of the WhatsApp card (T318). THE TOKEN: a number or a token that does not look like one
// never reaches the API, and no state an action returns (it is serialized to the browser) holds the token.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  connectWhatsapp: vi.fn(),
  checkWhatsapp: vi.fn(),
  disconnectWhatsapp: vi.fn(),
}));
vi.mock("../api/whatsapp", () => api);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import { AuthUnavailableError } from "../auth/session";
import {
  checkWhatsappAction,
  connectWhatsappAction,
  disconnectWhatsappAction,
} from "./whatsapp-actions";

const TOKEN = "EAAB-card-token-sentinel-5d2e";
const NUMBER = "104000000000001";
const START = { status: "idle" } as const;
const form = (fields: Record<string, string> = {}) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "en", business: ID, ...fields })) {
    data.set(name, value);
  }
  return data;
};
const connect = (fields: Record<string, string>) =>
  connectWhatsappAction(START, form({ phone_number_id: NUMBER, access_token: TOKEN, ...fields }));

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
});

describe("connectWhatsappAction", () => {
  it("sends the number and the token to the API once, and says the outcome with nothing of the token", async () => {
    api.connectWhatsapp.mockResolvedValue({ status: "ok", outcome: "connected" });
    const state = await connect({ phone_number_id: ` ${NUMBER} `, access_token: ` ${TOKEN} ` });
    expect(state).toEqual({ status: "connect", outcome: "connected" });
    expect(JSON.stringify(state)).not.toContain(TOKEN);
    expect(api.connectWhatsapp).toHaveBeenCalledTimes(1);
    expect(api.connectWhatsapp).toHaveBeenCalledWith("tok", ID, {
      phoneNumberId: NUMBER,
      token: TOKEN,
    });
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["letters in the number", { phone_number_id: "10400abc" }],
    ["an empty number", { phone_number_id: "" }],
    ["a number of 33 digits", { phone_number_id: "1".repeat(33) }],
    ["an empty token", { access_token: "" }],
    ["a token with a space inside", { access_token: "EAAB token" }],
    ["a token with a non-ASCII letter", { access_token: "EAABé" }],
    ["a token of 4097 characters", { access_token: "A".repeat(4097) }],
  ])("%s is `invalid` and never reaches the API", async (_name, fields) => {
    const state = await connect(fields);
    expect(state).toEqual({ status: "invalid" });
    expect(JSON.stringify(state)).not.toContain(TOKEN);
    expect(api.connectWhatsapp).not.toHaveBeenCalled();
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("a missing field is invalid too", async () => {
    const data = form({ phone_number_id: NUMBER });
    expect(await connectWhatsappAction(START, data)).toEqual({ status: "invalid" });
    expect(api.connectWhatsapp).not.toHaveBeenCalled();
  });

  it.each([
    ["forbidden", { status: "forbidden" }, { status: "forbidden" }],
    ["unavailable", { status: "unavailable" }, { status: "unavailable" }],
    ["not found", { status: "not_found" }, { status: "gone" }],
    ["anything else", { status: "refused" }, { status: "error" }],
  ])("the API's %s is said, and the page is not drawn again", async (_n, answer, state) => {
    api.connectWhatsapp.mockResolvedValue(answer);
    expect(await connect({})).toEqual(state);
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("a refused session goes to sign-in, back to the integrations page", async () => {
    api.connectWhatsapp.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => connect({}))).toBe(
      `/en/sign-in?next=%2Fbusinesses%2F${ID}%2Fintegrations`,
    );
  });

  it("no session reaches the API; auth down keeps what was typed (no redirect)", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError());
    expect(await connect({})).toEqual({ status: "unavailable" });
    expect(api.connectWhatsapp).not.toHaveBeenCalled();
  });

  it("a business id that is not one is an error before anything is asked", async () => {
    expect(await connect({ business: "nope" })).toEqual({ status: "error" });
    expect(session.requireUser).not.toHaveBeenCalled();
    expect(api.connectWhatsapp).not.toHaveBeenCalled();
  });
});

describe("checkWhatsappAction and disconnectWhatsappAction", () => {
  it("say what the API found, and draw the page again", async () => {
    api.checkWhatsapp.mockResolvedValue({ status: "ok", code: "token_refused" });
    expect(await checkWhatsappAction(START, form())).toEqual({
      status: "checked",
      code: "token_refused",
    });
    api.disconnectWhatsapp.mockResolvedValue({ status: "ok" });
    expect(await disconnectWhatsappAction(START, form())).toEqual({ status: "disconnected" });
    expect(next.refresh).toHaveBeenCalledTimes(2);
    expect(api.checkWhatsapp).toHaveBeenCalledWith("tok", ID);
    expect(api.disconnectWhatsapp).toHaveBeenCalledWith("tok", ID);
  });

  it("a refusal or a failure is said and nothing is drawn again", async () => {
    api.checkWhatsapp.mockResolvedValue({ status: "forbidden" });
    api.disconnectWhatsapp.mockResolvedValue({ status: "not_found" });
    expect(await checkWhatsappAction(START, form())).toEqual({ status: "forbidden" });
    expect(await disconnectWhatsappAction(START, form())).toEqual({ status: "gone" });
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("a refused session goes to sign-in", async () => {
    api.checkWhatsapp.mockResolvedValue({ status: "unauthenticated" });
    api.disconnectWhatsapp.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => checkWhatsappAction(START, form()))).toContain("sign-in");
    expect(await redirectTarget(() => disconnectWhatsappAction(START, form()))).toContain(
      "sign-in",
    );
  });
});
