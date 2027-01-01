import { expect, test, type Page } from "@playwright/test";
import { callApi } from "./support/api";
import { newBusiness } from "./support/details";
import { en, he } from "./support/messages";
import { completeCriticalFacts, publishDraft, simulateDraft } from "./support/publish";
import { toLastChapter } from "./support/setup";
import { shot } from "./support/shots";

// T370: the setup after the first publish, in a real browser with a scripted model (`support/chat_api.py`). By keyboard:
// a day's new hours are recorded and customers see them only after "פרסום"; the undo restores the Brain; a change that
// starts next month waits for approval; a price the owner is not sure of is listed by name, also after a reload; a
// message with nothing in it says so. On a desktop and a phone, in Hebrew and English.

test.setTimeout(240_000);

type Day = Record<"weekday" | "is_closed" | "opens_at" | "closes_at" | "source", unknown>;
// Friday's hours without the time the row was written.
const friday = async (page: Page, id: string) => {
  const brain = await callApi<{ hours: Day[] }>(page, "GET", `/v1/businesses/${id}/brain`);
  const { is_closed, opens_at, closes_at, source } = brain.hours.find((day) => day.weekday === 5)!;
  return { is_closed, opens_at, closes_at, source };
};

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "sideways scroll").toBe(0);
}

test("after the first publish the owner tells the setup what changed", async ({ page }) => {
  const id = await newBusiness(page, "setupafter");
  const api = `/v1/businesses/${id}`;
  await callApi(page, "POST", `${api}/brain/services`, {
    name: "תספורת",
    price_kind: "fixed",
    price_amount: "120",
  });
  await completeCriticalFacts(page, id);
  await toLastChapter(page, id);
  simulateDraft(id);
  await publishDraft(page, id);
  const liveVersion = () =>
    callApi<{ live: { version: number; created_at: string } }>(
      page,
      "GET",
      `${api}/snapshots/live`,
    );
  const published = await liveVersion();
  const before = await friday(page, id);
  expect(before.is_closed).toBe(true);

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/businesses/${id}/setup`);
  const composer = page.getByLabel(he("Setup.composerLabel"));
  const lines = page.getByTestId("closing-line");
  const tell = async (text: string, count: number) => {
    await composer.fill(text);
    await composer.press("Enter");
    await expect(lines).toHaveCount(count);
  };
  await expect(page.getByText(he("Setup.after.inviteLive"))).toBeVisible();

  // ---- a change: in the draft, not in the live version; its undo ---------------------------------------------------
  await tell("מעכשיו בשישי 9-12", 1);
  await expect(lines.last().getByRole("link")).toHaveAttribute("href", `/businesses/${id}/publish`);
  expect((await friday(page, id)).opens_at).toContain("09:00");
  expect(await liveVersion()).toEqual(published);
  await shot(page, "after-recorded-he-1440");
  await page.locator("[data-echo] summary").press("Enter");
  await page
    .locator("[data-echo]")
    .getByRole("button", { name: new RegExp(he("Setup.echo.undo")) })
    .press("Enter");
  await expect(page.locator("[data-undone]")).toBeFocused();
  await expect(lines).toHaveCount(0);
  expect(await friday(page, id)).toEqual(before);

  // ---- from next month: nothing is written, it waits --------------------------------------------------------------
  await tell("מהחודש הבא בשישי 9-12", 1);
  await expect(lines.last().getByRole("link")).toHaveAttribute("href", /view=suggestions/);
  await expect(lines.last()).toContainText(he("Setup.after.line.waitingLater").split("<")[0]!);
  await page.setViewportSize({ width: 375, height: 812 });
  await noSidewaysScroll(page);
  await lines.last().scrollIntoViewIfNeeded();
  await shot(page, "after-later-he-375-view", false);
  await page.setViewportSize({ width: 1440, height: 900 });
  expect(await friday(page, id)).toEqual(before);

  // ---- not sure: listed by name with its section; then nothing at all ----------------------------------------------
  await tell("פן נראה לי 90", 2);
  await tell("תודה רבה", 3);
  await expect(lines.last()).toHaveText(he("Setup.after.line.nothing"));
  const checkList = async () => {
    const list = page.getByTestId("left-out");
    await expect(list).toHaveCount(1);
    await expect(list.getByRole("listitem")).toContainText("פן");
    await expect(list.getByRole("link")).toHaveAttribute("href", /\/details\/services$/);
  };
  await checkList();
  await page.reload();
  await expect(lines).toHaveCount(3);
  await checkList();
  await noSidewaysScroll(page);
  await shot(page, "after-list-he-1440");

  await page.setViewportSize({ width: 375, height: 812 });
  await noSidewaysScroll(page);
  await composer.scrollIntoViewIfNeeded();
  await shot(page, "after-list-he-375");
  await shot(page, "after-list-he-375-view", false);
  await page.goto(`/en/businesses/${id}/setup`);
  await expect(lines.last()).toHaveText(en("Setup.after.line.nothing"));
  await noSidewaysScroll(page);
  await shot(page, "after-list-en-375");
  await page.setViewportSize({ width: 1440, height: 900 });
  await shot(page, "after-list-en-1440");

  // ---- an earlier chapter keeps the box too ------------------------------------------------------------------------
  await callApi(page, "POST", `${api}/onboarding/session/state`, {
    from_chapter: "ready",
    to_chapter: "hours",
  });
  await page.goto(`/businesses/${id}/setup`);
  await expect(composer).toBeVisible();
  await shot(page, "after-hours-he-1440");
});
