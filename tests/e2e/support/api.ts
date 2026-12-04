import { Buffer } from "node:buffer";
import type { Page } from "@playwright/test";
import { ports } from "./ports";

// Calls the API as the person signed in in `page`, for what a test needs to be there and does not test:
// the same routes, the same token and the same checks as the web app's own calls, only without the
// screens. The token is in the session cookie (one, or chunks `.0`, `.1`), which page scripts cannot read.
// It is never printed.
export async function accessToken(page: Page): Promise<string> {
  const chunks = (await page.context().cookies())
    .filter((cookie) => /^sb-.+-auth-token(\.\d+)?$/.test(cookie.name))
    .sort((a, b) => a.name.localeCompare(b.name, "en", { numeric: true }));
  const value = decodeURIComponent(chunks.map((cookie) => cookie.value).join(""));
  const json = value.startsWith("base64-")
    ? Buffer.from(value.slice("base64-".length), "base64url").toString("utf8")
    : value;
  return (JSON.parse(json) as { access_token: string }).access_token;
}

export async function callApi<T>(
  page: Page,
  method: "GET" | "POST" | "PUT" | "DELETE",
  path: string,
  body?: unknown,
): Promise<T> {
  const response = await fetch(`http://127.0.0.1:${ports.api}${path}`, {
    method,
    headers: {
      authorization: `Bearer ${await accessToken(page)}`,
      "content-type": "application/json",
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`${method} ${path} answered ${response.status}`);
  return (response.status === 204 ? null : await response.json()) as T;
}
