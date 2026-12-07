import { beforeEach, describe, expect, it, vi } from "vitest";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const brain = vi.hoisted(() => ({ readBrain: vi.fn() }));
vi.mock("../api/brain", () => brain);

import { AuthUnavailableError } from "../auth/session";
import { loadWebsiteGuess } from "./load";

const saying = (website: string | null | undefined) =>
  brain.readBrain.mockResolvedValue({
    status: "ok",
    brain: { location: website === undefined ? null : { city: "חולון", website } },
  });

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: "tok" });
});

// Where the website form starts in the setup's sources step (T207): the Brain's website when it plainly is an address.
describe("loadWebsiteGuess", () => {
  it("is the Brain's website, read with the session's token for this business", async () => {
    saying("https://www.dana.co.il");
    expect(await loadWebsiteGuess("he", ID)).toBe("https://www.dana.co.il");
    expect(brain.readBrain).toHaveBeenCalledWith("tok", ID, expect.anything());
  });

  it.each([
    ["no website", null],
    ["no location", undefined],
    ["a phrase, not an address", "האתר שלנו בקרוב"],
    ["no dot in the host", "localhost"],
    ["an IP", "192.168.1.1"],
  ])("is empty for %s", async (_why, website) => {
    saying(website);
    expect(await loadWebsiteGuess("he", ID)).toBe("");
  });

  it("is empty when the Brain cannot be read or the session service is down: the page is drawn without it", async () => {
    brain.readBrain.mockResolvedValue({ status: "error" });
    expect(await loadWebsiteGuess("he", ID)).toBe("");
    session.requireUser.mockRejectedValue(new AuthUnavailableError());
    expect(await loadWebsiteGuess("he", ID)).toBe("");
  });
});
