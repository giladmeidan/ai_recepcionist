import { expect, type Locator, type Page } from "@playwright/test";
import { callApi } from "./api";
import { type Locale, msg } from "./messages";
import { completeCriticalFacts, publishDraft } from "./publish";
import { webUrl } from "./ports";

// What the playground specs share. Copy comes from the web app's catalogues (`Playground.*`), never from
// a test.
export const t = (key: string, values?: Record<string, string>, locale: Locale = "he") =>
  msg(locale, `Playground.${key}`, values);

// The route a message is posted to. Playwright matches it, whatever the locale prefix.
export const RELAY = "**/playground/conversations/*/messages";

// A published version with one service, "תספורת אישה", at `price`, and a week to open on. Made through the API
// as the signed-in person (the details forms have their own tests). Returns what the next version needs.
export async function publishSalon(page: Page, businessId: string, price = 120) {
  const base = `/v1/businesses/${businessId}`;
  const { id } = await callApi<{ id: string }>(page, "POST", `${base}/brain/services`, {
    name: "תספורת אישה",
    price_kind: "fixed",
    price_amount: price,
    duration_minutes: 45,
  });
  await callApi(page, "PUT", `${base}/brain/weekly-hours`, {
    days: [0, 1, 2, 3, 4].map((weekday) => ({
      weekday,
      is_closed: false,
      opens_at: "09:00",
      closes_at: "18:00",
    })),
  });
  await completeCriticalFacts(page, businessId);
  await publishDraft(page, businessId);
  return { serviceId: id };
}

// The same salon with what the receptionist may do (T301): booking and keeping a lead on, her message on. The API
// behind the e2e (`chat_api.py`) has an empty in-memory calendar, so the booking tools are there.
export async function publishBookingSalon(page: Page, businessId: string) {
  const base = `/v1/businesses/${businessId}`;
  await callApi(page, "PUT", `${base}/brain/configuration`, {
    take_message: true,
    handoff: true,
    capture_lead: true,
    book: true,
    upselling: false,
    outside_hours: "as_usual",
    handoff_rules: [],
  });
  return publishSalon(page, businessId, 120);
}

// A new price, published as the next version.
export async function republish(page: Page, businessId: string, serviceId: string, price: number) {
  const base = `/v1/businesses/${businessId}`;
  await callApi(page, "PUT", `${base}/brain/services/${serviceId}`, {
    name: "תספורת אישה",
    price_kind: "fixed",
    price_amount: price,
    duration_minutes: 45,
  });
  await publishDraft(page, businessId);
}

export const playgroundUrl = (id: string) => `${webUrl}/businesses/${id}/playground`;

// The button that opens a chat names what it opens ("New chat on version 2", or the draft, T368).
const literal = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const NEW_CHAT = new RegExp(
  `^(${literal(t("newChatOn", { version: "@" })).replace("@", "\\d+")}|${literal(t("newChatOnDraft"))})$`,
);

export function chat(page: Page) {
  return {
    transcript: page.getByRole("region", { name: t("transcript") }),
    composer: page.getByLabel(t("composerLabel")),
    picker: page.getByLabel(t("versionLabel")),
    newChat: page.getByRole("button", { name: NEW_CHAT }),
    // "Send" while idle, "Sending…" for as long as a turn is on its way.
    send: page.getByRole("button", { name: t("send"), exact: true }),
    // The two live regions that read a finished reply out.
    announced: page.locator('[role="status"].sr-only'),
  };
}

// Starts a chat with the version already picked, and waits for the page to be a chat.
export async function startChat(page: Page): Promise<string> {
  const { newChat, composer } = chat(page);
  await newChat.click();
  await expect(page).toHaveURL(/[?&]chat=[0-9a-f-]{36}$/);
  await expect(composer).toBeFocused();
  return new URL(page.url()).searchParams.get("chat")!;
}

// Types a message and sends it with Enter, and does not wait for the answer (to look at it while it grows).
// It does wait for the page to be idle first: the page ignores Enter while a turn is running, so a message
// typed into a busy composer would just sit there.
export async function ask(page: Page, text: string): Promise<void> {
  const { composer, send } = chat(page);
  await expect(send).toBeVisible();
  await composer.fill(text);
  await composer.press("Enter");
}

// Types a message, sends it, and waits for the end of the turn: the composer was emptied (the page took the
// message) and the button says "Send" again (nothing is on its way). The next step can then start at once.
export async function say(page: Page, text: string): Promise<void> {
  const { composer, send } = chat(page);
  await ask(page, text);
  await expect(composer).toHaveValue("");
  await expect(send).toBeVisible();
}

// The last paragraph of the last turn: the reply's text, or, while nothing has come, the customer's own.
export const lastText = (transcript: Locator) =>
  transcript.locator("ol > li").last().locator("p").last();
