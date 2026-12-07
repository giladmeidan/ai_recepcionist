import { readFileSync } from "node:fs";
import path from "node:path";
import { expect } from "@playwright/test";

// The local mail catcher (Mailpit), shared by every session and run on the machine. Everything here
// works on ONE address, never on the whole mailbox: a search for `to:"<address>"`, so a run sees and
// removes only its own mail. `DELETE /api/v1/messages` without ids would empty the box for everybody
// and is never called. The address holds the run's random tag (`emailOf`), so parallel runs never see
// each other's messages.

// `local_smtp.port` of supabase/config.jsonc: the port of Mailpit's web interface and API, read the
// way `admin-sql.ts` reads `project_id`. No new variable, so a changed port is one edit in one place.
export function mailpitUrl(): string {
  const config = readFileSync(path.resolve(__dirname, "../../../supabase/config.jsonc"), "utf8");
  const found = /"local_smtp"\s*:\s*\{[^}]*?"port"\s*:\s*(\d+)/.exec(config);
  if (found === null) throw new Error("no local_smtp.port in supabase/config.jsonc");
  return `http://127.0.0.1:${found[1]}`;
}

// The exact shape `emailOf` makes. An address of any other shape is refused, so an empty or wide
// query can never be sent (an empty `to:` would match every message).
const RUN_EMAIL = /^e2e-[a-z]+-[0-9a-f]{8}@example\.com$/;

export function queryFor(address: string): string {
  if (!RUN_EMAIL.test(address)) throw new Error("not an e2e test address");
  return `to:"${address}"`;
}

type Summary = { ID: string };

async function search(address: string): Promise<Summary[]> {
  const url = `${mailpitUrl()}/api/v1/search?query=${encodeURIComponent(queryFor(address))}&limit=50`;
  const response = await fetch(url);
  if (!response.ok) throw new Error(`mailpit search answered ${response.status}`);
  const body = (await response.json()) as { messages?: Summary[] };
  return body.messages ?? [];
}

export async function countMessagesTo(address: string): Promise<number> {
  return (await search(address)).length;
}

// Removes the messages to this one address, and nothing else.
export async function deleteMessagesTo(address: string): Promise<void> {
  const url = `${mailpitUrl()}/api/v1/search?query=${encodeURIComponent(queryFor(address))}`;
  const response = await fetch(url, { method: "DELETE" });
  if (!response.ok) throw new Error(`mailpit delete answered ${response.status}`);
}

// Waits (polling, up to 15 s) for the message to `address`, requires that there is exactly one, and
// returns the `/auth/v1/verify` link in it with the HTML's `&amp;` decoded. Both the HTML and the text
// of Auth's email hold the link. The result holds a token: never print it.
export async function recoveryLinkTo(address: string): Promise<string> {
  queryFor(address); // refuse a bad address before anything is polled
  await expect
    .poll(async () => (await search(address)).length, {
      message: "a message for this run's address in Mailpit",
      timeout: 15_000,
      intervals: [250, 500, 1000],
    })
    .toBeGreaterThan(0);
  const messages = await search(address);
  // The number, not the list: a failed assertion prints what it was given, and Mailpit's summaries
  // carry a snippet of the mail, which for Auth's email may hold the link and its token.
  expect(messages.length, "messages for this run's address (exactly one)").toBe(1);

  const response = await fetch(`${mailpitUrl()}/api/v1/message/${messages[0]!.ID}`);
  if (!response.ok) throw new Error(`mailpit message answered ${response.status}`);
  const message = (await response.json()) as { HTML?: string; Text?: string };
  const fromHtml = /href="(https?:\/\/[^"]*\/auth\/v1\/verify[^"]*)"/.exec(message.HTML ?? "");
  const fromText = /(https?:\/\/\S*\/auth\/v1\/verify\S*)/.exec(message.Text ?? "");
  const link = fromHtml?.[1]?.replaceAll("&amp;", "&") ?? fromText?.[1];
  if (!link) throw new Error("the message holds no /auth/v1/verify link");
  return link;
}

// Waits (polling, up to 15 s) for the message to `address`, requires that there is exactly one, and
// returns the 6-digit sign-in code in its text (T214). The code is a credential for that account: the
// caller never prints it, and a failing assertion below never holds it (only counts are asserted, and
// an unusable message is reported without its text).
export async function signInCodeTo(address: string): Promise<string> {
  queryFor(address); // refuse a bad address before anything is polled
  await expect
    .poll(async () => (await search(address)).length, {
      message: "a message for this run's address in Mailpit",
      timeout: 15_000,
      intervals: [250, 500, 1000],
    })
    .toBeGreaterThan(0);
  const messages = await search(address);
  expect(messages.length, "messages for this run's address (exactly one)").toBe(1);

  const response = await fetch(`${mailpitUrl()}/api/v1/message/${messages[0]!.ID}`);
  if (!response.ok) throw new Error(`mailpit message answered ${response.status}`);
  const message = (await response.json()) as { Text?: string };
  const text = message.Text ?? "";
  // The mail holds only the code, no link: a number of exactly 6 digits.
  const code = /(?<![\d])(\d{6})(?![\d])/.exec(text)?.[1];
  if (!code) throw new Error("the message holds no 6-digit code (its text is not printed)");
  if (/https?:\/\//.test(text)) throw new Error("the sign-in message holds a link; it must not");
  return code;
}
