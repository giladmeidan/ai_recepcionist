import { expect, type Page } from "@playwright/test";
import { ports, webUrl } from "./ports";

// Google as the browser specs play it (T303, T354). The API's fake Google answers the token and calendar calls in its own
// process; its consent page is played here.

export type Grant = "full" | "partial" | "norefresh" | "denied";

// Google's consent page, as the owner would answer it. Only the authorization endpoint is answered; nothing else of
// Google's is ever reached from the browser.
export async function playGoogle(page: Page, grant: Grant): Promise<void> {
  await page.unroute("https://accounts.google.com/**");
  await page.route("https://accounts.google.com/**", async (route) => {
    const asked = new URL(route.request().url());
    expect(asked.origin + asked.pathname).toBe("https://accounts.google.com/o/oauth2/v2/auth");
    const redirect = new URL(asked.searchParams.get("redirect_uri")!);
    expect(redirect.href).toBe(`${webUrl}/auth/google-calendar`);
    const state = asked.searchParams.get("state")!;
    if (grant === "denied") {
      redirect.searchParams.set("error", "access_denied");
    } else {
      const code = `fakecode.${asked.searchParams.get("code_challenge")}`;
      redirect.searchParams.set("code", grant === "full" ? code : `${code}.${grant}`);
    }
    redirect.searchParams.set("state", state);
    await route.fulfill({ status: 302, headers: { location: redirect.href } });
  });
}

export type GoogleEvent = {
  id: string;
  start: string;
  end: string;
  summary?: string;
  recurrence?: string[];
};

const door = `http://127.0.0.1:${ports.api}/__e2e/google`;

// What stands in the one calendar of the fake Google (`chat_api.py`). Every business of the run that is connected shares
// it, so only one spec file writes in it, and its tests run one after the other.
export async function inGoogle(
  page: Page,
): Promise<{ id: string; summary: string; start: string }[]> {
  return (await page.request.get(door)).json();
}

export async function scriptGoogle(
  page: Page,
  said: {
    events?: GoogleEvent[];
    edit?: { id: string; start?: string; end?: string; cancelled?: boolean };
    fail?: [operation: string, kind: string, times: number];
    slow?: [operation: string, seconds: number];
  },
): Promise<void> {
  expect((await page.request.post(door, { data: said })).ok()).toBe(true);
}
