import { expect, test, type Page } from "@playwright/test";
import { setDiaryMode } from "./support/admin-sql";
import { callApi } from "./support/api";
import { newBusiness } from "./support/details";
import { he } from "./support/messages";
import { webUrl } from "./support/ports";
import { shot } from "./support/shots";

// T350, "הגדרת התורים" in a real browser with the real API: pick a template by keyboard, read its review, apply it,
// change a rule and reload; a refused value stays at its field; the same template again has nothing to confirm; and a
// change made while a review is open saves nothing. Screenshots go to `E2E_SHOTS`
// (`E2E_SHOTS=tasks/evidence/T350 make e2e E2E_ARGS='diary-settings.spec.ts'`).

test.setTimeout(150_000);

const s = (key: string, values?: Record<string, string>) => he(`Diary.setup.${key}`, values);

type Settings = {
  template: string | null;
  min_notice_minutes: number;
  horizon_days: number;
  gap_minutes: number;
  questions: string[];
};
type Service = { name: string; duration_minutes: number | null; price_amount: string | null };

async function look(page: Page, name: string) {
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    // The sidebar and the preview stick to the window: from the top, a full-page picture shows them in place.
    await page.evaluate(() => window.scrollTo(0, 0));
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, `${name} does not scroll sideways at ${width}`).toBe(0);
    await shot(page, `settings-${name}-he-${width}`);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const title = (page: Page, name: string) =>
  page.getByRole("heading", { level: 1, name, exact: true });
const field = (page: Page, key: string) => page.getByLabel(s(`form.${key}`), { exact: true });
const minutes = (page: Page, name: string) =>
  page.getByLabel(s("review.minutesLabel", { name }), { exact: true });

test("הגדרת התורים: pick a template, review, apply, change a rule and reload", async ({ page }) => {
  const id = await newBusiness(page, "diarysettings");
  const api = `/v1/businesses/${id}`;
  const path = `/businesses/${id}/diary/settings`;
  const settings = () => callApi<Settings>(page, "GET", `${api}/diary/settings`);
  const services = async () =>
    (await callApi<{ services: Service[] }>(page, "GET", `${api}/brain`)).services;
  const length = async (name: string) =>
    (await services()).find((one) => one.name === name)?.duration_minutes;
  for (const service of [
    { name: "תספורת אישה", price_kind: "fixed", price_amount: "150" },
    { name: "צבע שורש" },
    { name: "פן", duration_minutes: 45 },
    { name: "ייעוץ" },
  ]) {
    await callApi(page, "POST", `${api}/brain/services`, service);
  }
  setDiaryMode(id, "own");

  // The four templates, the hair salon's marked, and the sidebar's entry.
  await page.goto(path);
  await expect(title(page, s("cards.title"))).toBeVisible();
  await expect(page.locator("[data-template]")).toHaveCount(4);
  await expect(page.locator('[data-template="hair_salon"]')).toContainText(s("cards.fits"));
  await expect(page.locator('[data-template="hair_salon"]')).toContainText("מה אורך השיער?");
  await expect(page.locator('[data-template="barbershop"]')).not.toContainText(s("cards.fits"));
  await expect(
    page.getByRole("link", { name: he("Sidebar.diarySettings"), exact: true }),
  ).toHaveAttribute("aria-current", "page");
  await look(page, "templates");

  // By keyboard: the review opens with the focus on its title, and nothing is saved yet.
  const hair = s("templates.hair_salon.name");
  await button(page, s("cards.chooseLabel", { name: hair })).press("Enter");
  await expect(title(page, s("review.title", { name: hair }))).toBeFocused();
  await expect(page.locator('[data-review="changes"] [data-rule]')).toHaveCount(1);
  await expect(minutes(page, "תספורת אישה")).toHaveValue("60");
  await expect(minutes(page, "צבע שורש")).toHaveValue("90");
  // A treatment with a length gets none, and one the template does not know is only counted.
  await expect(minutes(page, "פן")).toHaveCount(0);
  await expect(page.locator('[data-review="lengths"]')).toContainText(s("review.unmatchedLink"));
  await minutes(page, "צבע שורש").fill("100");
  expect((await settings()).template).toBeNull();
  await look(page, "review");

  await button(page, s("review.confirm")).press("Enter");
  await expect(page.locator('[data-applied="all"]')).toContainText("צבע שורש");
  await expect(page.getByText(s("form.byTemplate", { name: hair }))).toBeVisible();
  expect(await settings()).toMatchObject({
    template: "hair_salon",
    questions: ["מה אורך השיער?"],
  });
  expect(await length("תספורת אישה")).toBe(60);
  expect(await length("צבע שורש")).toBe(100);
  expect(await length("פן")).toBe(45);
  expect((await services()).find((one) => one.name === "תספורת אישה")?.price_amount).toBe("150.00");

  // A rule changed: the preview follows before anything is saved.
  await field(page, "notice").fill("48");
  await expect(page.locator("[data-preview-limits]")).toContainText("48");
  expect((await settings()).min_notice_minutes).toBe(120);
  await field(page, "notice").fill("3");
  await button(page, s("form.save")).press("Enter");
  await expect(page.locator('[data-result="saved"]')).toBeVisible();
  await page.reload();
  await expect(field(page, "notice")).toHaveValue("3");
  expect((await settings()).min_notice_minutes).toBe(180);
  await expect(page.getByText(s("form.health"), { exact: true })).toBeVisible();
  await look(page, "form");

  // Typed and not saved: changing the template asks first, and staying keeps what was typed. (With nothing typed it
  // goes at once, as below.)
  await field(page, "gap").fill("20");
  const ask = page.getByRole("dialog", { name: s("form.leave.title") });
  const answer = (key: string) =>
    ask.getByRole("button", { name: s(`form.leave.${key}`), exact: true }).press("Enter");
  await button(page, s("form.change")).press("Enter");
  await expect(ask).toBeVisible();
  await answer("cancel");
  await expect(field(page, "gap")).toHaveValue("20");
  await button(page, s("form.change")).press("Enter");
  // T389: closed and opened again before the browser's late `close` event of the first closing came: it stays open.
  await expect(ask).toBeVisible();
  const opener = await button(page, s("form.change")).elementHandle();
  const stayed = await ask.evaluate(async (dialog, again) => {
    dialog.querySelector<HTMLElement>("[data-autofocus]")!.click();
    await Promise.resolve();
    const closed = !(dialog as HTMLDialogElement).open;
    (again as HTMLElement).click();
    await new Promise((done) => setTimeout(done, 200));
    return { closed, open: (dialog as HTMLDialogElement).open };
  }, opener);
  expect(stayed).toEqual({ closed: true, open: true });
  await answer("confirm");
  await expect(title(page, s("cards.title"))).toBeFocused();
  await button(page, s("cards.back")).press("Enter");
  await expect(field(page, "gap")).toHaveValue("0");

  // Out of the API's limits: said at the field, and what was typed stays.
  await field(page, "days").fill("500");
  await button(page, s("form.save")).click();
  await expect(page.getByText(s("form.problems.days"), { exact: true })).toBeVisible();
  await expect(field(page, "days")).toBeFocused();
  await expect(field(page, "days")).toHaveValue("500");
  expect((await settings()).horizon_days).toBe(30);
  await page.reload();

  // Questions: three at most, and an added one is saved.
  await button(page, s("form.add")).click();
  await expect(page.getByLabel(s("form.question", { n: "2" }), { exact: true })).toBeFocused();
  await page.keyboard.type("יש העדפה לשעה?");
  await button(page, s("form.add")).click();
  await expect(button(page, s("form.add"))).toHaveAttribute("aria-disabled", "true");
  await button(page, s("form.save")).click();
  await expect(page.locator('[data-result="saved"]')).toBeVisible();
  expect((await settings()).questions).toEqual(["מה אורך השיער?", "יש העדפה לשעה?"]);

  // The same template again: what the owner set stays, and there is nothing to confirm.
  await button(page, s("form.change")).click();
  await button(page, s("cards.chooseLabel", { name: hair })).click();
  await expect(page.locator('[data-review="kept"] [data-rule]')).toHaveCount(2);
  await expect(page.getByText(s("review.nothing"), { exact: true })).toBeVisible();
  await expect(button(page, s("review.confirm"))).toBeDisabled();
  await button(page, s("review.back")).click();

  // The settings change while a review is open: nothing is saved, and the review is made again.
  const barber = s("templates.barbershop.name");
  await button(page, s("form.change")).click();
  await button(page, s("cards.chooseLabel", { name: barber })).click();
  await expect(page.locator('[data-review="changes"]')).toBeVisible();
  const before = await settings();
  await callApi(page, "PUT", `${api}/diary/settings`, {
    ...before,
    mode: undefined,
    paused_at: undefined,
    waitlist: undefined,
    gap_minutes: 5,
  });
  await button(page, s("review.confirm")).click();
  await expect(page.getByRole("alert").filter({ hasText: s("review.changed") })).toBeFocused();
  expect(await settings()).toMatchObject({ template: "hair_salon", gap_minutes: 5 });
  await expect(page.locator('[data-review="kept"] [data-rule="gap_minutes"]')).toBeVisible();

  expect(page.url()).toBe(`${webUrl}${path}`);
});
