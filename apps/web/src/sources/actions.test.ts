import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn(), currentSession: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
  currentSession: session.currentSession,
}));
const api = vi.hoisted(() => ({ addWebsite: vi.fn(), readSources: vi.fn() }));
vi.mock("../api/sources", () => api);

import { AuthUnavailableError } from "../auth/session";
import { addWebsiteAction, readSourcesAction } from "./actions";

const SOURCE = { id: "55555555-5555-4555-8555-555555555555", name: "dana.co.il" };
const ask = (address: string | null, fields: Record<string, string> = {}) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "he", business: ID, ...fields })) {
    data.set(name, value);
  }
  if (address !== null) data.set("address", address);
  return addWebsiteAction(data);
};

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
});

// The server action behind "קריאת אתר" (T207 review Q11).
describe("addWebsiteAction", () => {
  it("sends the address as typed, for the form's business, with the session's token", async () => {
    api.addWebsite.mockResolvedValue({ status: "ok", source: SOURCE, duplicate: false });
    expect(await ask("  dana.co.il")).toEqual({
      status: "added",
      source: SOURCE,
      duplicate: false,
    });
    expect(api.addWebsite).toHaveBeenCalledWith("tok", ID, "  dana.co.il");
  });

  it("tells a duplicate from a new one", async () => {
    api.addWebsite.mockResolvedValue({ status: "ok", source: SOURCE, duplicate: true });
    expect(await ask("dana.co.il")).toMatchObject({ status: "added", duplicate: true });
  });

  it("passes a refusal's code on", async () => {
    api.addWebsite.mockResolvedValue({ status: "refused", code: "website_in_progress" });
    expect(await ask("dana.co.il")).toEqual({ status: "refused", code: "website_in_progress" });
  });

  it("sends nothing for an address of more than 10,000 characters, and takes 10,000", async () => {
    expect(await ask("a".repeat(10_001))).toEqual({ status: "refused", code: "address_invalid" });
    expect(api.addWebsite).not.toHaveBeenCalled();
    api.addWebsite.mockResolvedValue({ status: "ok", source: SOURCE, duplicate: false });
    expect(await ask("a".repeat(10_000))).toMatchObject({ status: "added" });
    expect(api.addWebsite).toHaveBeenCalledTimes(1);
  });

  it("sends nothing when the address is not a string", async () => {
    expect(await ask(null)).toEqual({ status: "refused", code: "address_invalid" });
    expect(api.addWebsite).not.toHaveBeenCalled();
  });

  it("does not ask the API for a form with no business, or while sign-in is unavailable", async () => {
    expect(await ask("dana.co.il", { business: "nope" })).toEqual({
      status: "refused",
      code: null,
    });
    session.requireUser.mockRejectedValue(new AuthUnavailableError());
    expect(await ask("dana.co.il")).toEqual({ status: "refused", code: null });
    expect(api.addWebsite).not.toHaveBeenCalled();
  });

  it("goes to sign-in when the API refuses the token", async () => {
    api.addWebsite.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => ask("dana.co.il"))).toContain("/sign-in");
  });
});

// The list's poll (T206). `stay`: this tab holds an upload that a move to sign-in would lose (T378).
describe("readSourcesAction", () => {
  const read = (fields: Record<string, string> = {}) => {
    const data = new FormData();
    for (const [name, value] of Object.entries({ locale: "he", business: ID, ...fields })) {
      data.set(name, value);
    }
    return readSourcesAction(data);
  };
  const list = { status: "ok", sources: [SOURCE] };

  beforeEach(() => {
    session.currentSession.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  });

  it.each<[Record<string, string>]>([[{}], [{ stay: "1" }]])(
    "reads with the session's token (%o)",
    async (fields) => {
      api.readSources.mockResolvedValue(list);
      expect(await read(fields)).toEqual(list);
      expect(api.readSources).toHaveBeenCalledWith("tok", ID);
    },
  );

  it("goes to sign-in when the API refuses the token", async () => {
    api.readSources.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => read())).toContain("/sign-in");
  });

  it("answers 'signed out' to a screen that stays, with no session or a token the API refuses", async () => {
    session.currentSession.mockResolvedValue(null);
    expect(await read({ stay: "1" })).toEqual({ status: "signed_out" });
    expect(api.readSources).not.toHaveBeenCalled();
    // The call that would redirect by itself is not made.
    expect(session.requireUser).not.toHaveBeenCalled();
    session.currentSession.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
    api.readSources.mockResolvedValue({ status: "unauthenticated" });
    expect(await read({ stay: "1" })).toEqual({ status: "signed_out" });
  });

  it("stays too while sign-in is unavailable, and asks nothing for a form with no business", async () => {
    expect(await read({ stay: "1", business: "nope" })).toEqual({ status: "error" });
    session.currentSession.mockRejectedValue(new AuthUnavailableError());
    expect(await read({ stay: "1" })).toEqual({ status: "unavailable" });
    expect(api.readSources).not.toHaveBeenCalled();
  });
});
