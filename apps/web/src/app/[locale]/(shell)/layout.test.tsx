import { AuthRetryableFetchError } from "@supabase/supabase-js";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../../../auth/test-support";
import {
  catalogues,
  expectHeaderFrame,
  expectNoAccountEntries,
  html,
} from "../../../test-support/businesses";

vi.mock("next/navigation", async (original) =>
  (await import("../../../test-support/navigation")).withNavigation(await original()),
);
const session = vi.hoisted(() => ({ currentSession: vi.fn() }));
vi.mock("../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../auth/session")>()),
  currentSession: session.currentSession,
}));

import { AuthUnavailableError } from "../../../auth/session";
import HomeLayout from "./layout";

const layout = (locale: string) =>
  HomeLayout({ params: Promise.resolve({ locale }), children: <main>page body</main> });

beforeEach(() => {
  session.currentSession.mockReset();
});

// T228: `/` and `/en` are for a visitor. A signed-in person goes to their businesses; the check is in
// the layout, above `loading.tsx`, so that the redirect is a real 307.
describe.each([
  ["he", "/businesses"],
  ["en", "/en/businesses"],
] as const)("home layout in %s", (locale, list) => {
  it("sends a signed-in person to the list of businesses, in the same language", async () => {
    session.currentSession.mockResolvedValue({ claims: {}, accessToken: "tok" });
    expect(await redirectTarget(() => layout(locale))).toBe(list);
  });

  it.each([
    ["signed out", () => session.currentSession.mockResolvedValue(null)],
    [
      "a session that cannot be checked",
      () => session.currentSession.mockRejectedValue(new AuthUnavailableError("down")),
    ],
  ])("%s: renders the page in the signed-out frame", async (_case, arrange) => {
    arrange();
    const out = html(locale, await layout(locale));
    expectHeaderFrame(out, locale);
    expectNoAccountEntries(out, locale);
    expect(out.match(/<main>page body<\/main>/g)).toHaveLength(1);
    expect(out).toContain(catalogues[locale].AuthEditorial.headline);
  });

  // Next's redirect and its "this page is dynamic" signal are thrown errors too: a wide catch would hide
  // them.
  it("does not swallow any other error", async () => {
    session.currentSession.mockRejectedValue(new AuthRetryableFetchError("x", 0));
    await expect(layout(locale)).rejects.toBeInstanceOf(AuthRetryableFetchError);
  });
});

describe("home layout: a locale that does not exist", () => {
  it("is a 404 and checks no session", async () => {
    await expect(layout("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
    expect(session.currentSession).not.toHaveBeenCalled();
  });
});
