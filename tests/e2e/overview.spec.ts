import { randomUUID } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { connectWhatsapp, whatsappNeedsReconnect } from "./support/admin-sql";
import { callApi } from "./support/api";
import { newBusiness } from "./support/details";
import { en, he } from "./support/messages";
import { webUrl } from "./support/ports";
import { completeCriticalFacts, publishDraft, setHandoff } from "./support/publish";
import { customerWrites } from "./support/whatsapp";

// T366: "סקירה" in a real browser. A new business sees the setup first and no zeros; the status names the first thing
// missing, with the link to its fix, and says "פעילה" only when nothing is; and with the page open and untouched a
// customer who asks for a person appears, and goes once she is answered.

test.setTimeout(420_000);

const d = (key: string) => he(`Dashboard.${key}`);
// The criterion's mark for a change to show on an untouched page.
const DRAW_MS = 65_000;

const section = (page: Page, heading: string) =>
  page
    .locator("main section")
    .filter({ has: page.getByRole("heading", { name: heading, exact: true }) });

async function noSidewaysScroll(page: Page, where: string) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `sideways scroll of ${where}`).toBe(0);
}

test("סקירה: from a new business to a live one, and a customer who waits", async ({ page }) => {
  const id = await newBusiness(page, "overview");
  const api = `/v1/businesses/${id}`;
  const main = page.locator("main");
  const status = (key: string) => section(page, d(`status.${key}`));

  // ---- a new business: the setup first, nothing counted, no zero ------------------------------------------------
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/businesses/${id}`);
  await expect(main.locator("section").first()).toContainText(d("setupTitle"));
  await expect(status("notPublished")).toBeVisible();
  await expect(status("notPublished").getByRole("link")).toHaveAttribute(
    "href",
    `/businesses/${id}/publish`,
  );
  await expect(main.getByRole("heading", { name: d("week.title") })).toHaveCount(0);
  await expect(main.getByText("0", { exact: true })).toHaveCount(0);

  // ---- published, WhatsApp not connected: the link leads to the fix ---------------------------------------------
  await callApi(page, "POST", `${api}/brain/services`, {
    name: "תספורת אישה",
    price_kind: "fixed",
    price_amount: 120,
    duration_minutes: 45,
  });
  await completeCriticalFacts(page, id);
  await setHandoff(page, id, true);
  await publishDraft(page, id);
  await page.reload();
  await expect(main.getByText(d("status.live"))).toHaveCount(0);
  await status("whatsappNone").getByRole("link").click();
  await expect(page).toHaveURL(`${webUrl}/businesses/${id}/integrations`);

  // ---- a number of its own: connected, then in need of a reconnect ----------------------------------------------
  await callApi(page, "POST", `${api}/channels/whatsapp/connect`, {
    phone_number_id: `${Date.now()}`,
    access_token: "fake-token",
  });
  await page.goto(`/businesses/${id}`);
  await expect(status("live")).toContainText(d("chips.connected"));
  whatsappNeedsReconnect(id);
  await page.reload();
  await expect(status("whatsappReconnect").getByRole("link")).toHaveAttribute(
    "href",
    `/businesses/${id}/integrations`,
  );
  await expect(main.getByText(d("status.live"))).toHaveCount(0);
  await callApi(page, "DELETE", `${api}/channels/whatsapp`);

  // ---- connected: live, and a salon with no chat yet says so in one line ----------------------------------------
  const account = connectWhatsapp(id);
  await page.goto(`/businesses/${id}`);
  // The chip says it is the local simulator.
  await expect(status("live")).toContainText(d("chips.simulator"));
  await expect(status("live").getByRole("link")).toHaveCount(0);
  await expect(section(page, d("week.title"))).toContainText(d("week.noChats"));
  const waiting = section(page, d("waiting.title"));
  await expect(waiting).toContainText(d("waiting.none"));

  // ---- the page, open and untouched: she asks for a person ------------------------------------------------------
  const google = main.getByRole("link", { name: d("today.openGoogle") });
  await google.focus();
  await page.evaluate(() => Object.assign(window, { untouched: true }));
  customerWrites(account, { id: "IL.3660000000001", phone: "972501234111" }, "אני רוצה נציג");
  const row = waiting.getByRole("link").filter({ hasText: "4111" });
  await expect(row).toBeVisible({ timeout: DRAW_MS });
  await expect(row).toContainText("אני רוצה נציג");
  const badge = page.locator('nav a[href$="/conversations"] span[dir="ltr"]');
  await expect(badge).toHaveText("1");
  await expect(google).toBeFocused();
  await expect(section(page, d("week.title")).locator('[data-metric="customers"]')).toContainText(
    "1",
  );
  // "שיחות" says the same number.
  const inbox = await page.context().newPage();
  await inbox.goto(`/businesses/${id}/conversations`);
  await expect(
    inbox.getByRole("link", { name: `${he("Conversations.list.paused")} 1`, exact: true }),
  ).toBeVisible();
  await inbox.close();

  // Answered: she is gone, with no touch of the page.
  const chat = new URL((await row.getAttribute("href"))!, webUrl).searchParams.get("chat")!;
  await callApi(page, "POST", `${api}/conversations/${chat}/replies`, {
    text: "שלום, כאן הצוות.",
    client_key: randomUUID(),
  });
  await expect(row).toHaveCount(0, { timeout: DRAW_MS });
  await expect(waiting).toContainText(d("waiting.none"));
  await expect(badge).toHaveCount(0);
  expect(await page.evaluate(() => "untouched" in window)).toBe(true);
  // ---- every width, both languages: one heading and no sideways scroll ------------------------------------------
  for (const width of [375, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    for (const [prefix, title] of [
      ["", d("week.title")],
      ["/en", en("Dashboard.week.title")],
    ]) {
      await page.goto(`${webUrl}${prefix}/businesses/${id}`);
      await expect(main.getByRole("heading", { name: title! })).toBeVisible();
      await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
      await noSidewaysScroll(page, `${prefix || "/he"} at ${width}`);
    }
  }
});
