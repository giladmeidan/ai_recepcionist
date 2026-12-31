import { expect, test, type Locator, type Page } from "@playwright/test";
import { callApi } from "./support/api";
import { newBusiness } from "./support/details";
import { he } from "./support/messages";
import { shot } from "./support/shots";

// T351 in a real browser with the real API and a scripted reading (`support/chat_api.py`): the setup's last chapter
// offers our diary, the draft is checked by keyboard, a confirm and the switch are refused while an item waits, and
// after the confirm the team is in the diary and the switch works. A "no" is remembered, and a deleted draft blocks
// nothing. Screenshots go to `E2E_SHOTS` (`E2E_SHOTS=tasks/evidence/T351 make e2e E2E_ARGS='diary-draft.spec.ts'`).

test.setTimeout(180_000);

const d = (key: string, values?: Record<string, string>) => he(`Diary.draft.${key}`, values);
const button = (scope: Page | Locator, name: string) =>
  scope.getByRole("button", { name, exact: true });
const named = (action: string, label: string, name = "") =>
  d("actions.named", { action: d(`actions.${action}`), label: d(`label.${label}`, { name }) });
const title = (page: Page, key: string) =>
  page.getByRole("heading", { level: 1, name: d(key), exact: true });
const cards = (page: Page) => page.locator("[data-open-item]");

const WEEK = [0, 1, 2, 3, 4, 5, 6].map((weekday) =>
  weekday === 6
    ? { weekday, is_closed: true }
    : {
        weekday,
        is_closed: false,
        opens_at: "09:00",
        closes_at: weekday === 5 ? "13:00" : "18:00",
      },
);

// A salon with a team, told through the Brain's own routes, its setup moved to the last chapter.
async function salonAtTheEnd(page: Page, user: string) {
  const id = await newBusiness(page, user);
  const api = `/v1/businesses/${id}`;
  for (const service of [
    { name: "תספורת אישה", price_kind: "fixed", price_amount: "150" },
    { name: "צבע שורש" },
    { name: "פן", duration_minutes: 45 },
  ]) {
    await callApi(page, "POST", `${api}/brain/services`, service);
  }
  for (const employee of [
    { name: "נועה", notes: "עובדת ב׳, ד׳ ו-ה׳.", specialties: "תספורות" },
    { name: "שירן", notes: "בצוות בימים א׳ עד ג׳ מ-10:00 עד 16:00.", specialties: "צבע" },
    { name: "דנה" },
  ]) {
    await callApi(page, "POST", `${api}/brain/employees`, employee);
  }
  await callApi(page, "PUT", `${api}/brain/policies`, {
    policies: [{ topic: "cancellation", statement: "אפשר לבטל עד 48 שעות לפני התור." }],
  });
  await callApi(page, "PUT", `${api}/brain/weekly-hours`, { days: WEEK });
  await callApi(page, "POST", `${api}/onboarding/session`);
  await callApi(page, "POST", `${api}/onboarding/session/sources`, { has_sources: false });
  for (let i = 0; i < 8; i += 1) {
    const { chapter } = await callApi<{ chapter: string }>(
      page,
      "GET",
      `${api}/onboarding/session`,
    );
    if (chapter === "ready") break;
    const { next_chapter } = await callApi<{ next_chapter: string }>(
      page,
      "GET",
      `${api}/onboarding-status`,
    );
    await callApi(page, "POST", `${api}/onboarding/session/state`, {
      from_chapter: chapter,
      to_chapter: next_chapter,
    });
  }
  const staff = async () =>
    (await callApi<{ staff: { name: string }[] }>(page, "GET", `${api}/diary/staff`)).staff.map(
      (one) => one.name,
    );
  return { id, api, staff };
}

async function look(page: Page, name: string) {
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await page.evaluate(() => window.scrollTo(0, 0));
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, `${name} does not scroll sideways at ${width}`).toBe(0);
    await shot(page, `draft-${name}-he-${width}`);
  }
}

test("the setup offers our diary, the draft is checked by keyboard, and confirmed", async ({
  page,
}) => {
  const { id, api, staff } = await salonAtTheEnd(page, "diarydraft");

  await page.goto(`/businesses/${id}/setup`);
  const offer = page.locator('[data-offer="open"]');
  await expect(offer).toContainText(d("offer.badge"));
  await expect(offer).not.toContainText("₪");
  await look(page, "offer");
  await button(offer, d("offer.show")).press("Enter");

  await expect(page).toHaveURL(new RegExp(`/businesses/${id}/diary/draft$`));
  await expect(title(page, "title")).toBeVisible();
  await expect(cards(page)).toHaveCount(7);
  await expect(page.locator('[data-open-item="cancel"]')).toContainText(
    "אפשר לבטל עד 48 שעות לפני התור",
  );
  await expect(page.locator("main")).toContainText(d("words.nobody"));
  expect(await staff()).toEqual([]);
  await look(page, "check");

  // Confirming is refused while items wait, and they are named.
  await button(page, d("confirm")).press("Enter");
  const blocked = page.locator("[data-blocked]");
  await expect(blocked).toBeFocused();
  await expect(blocked).toContainText(d("label.hours", { name: "נועה" }));
  await expect(blocked).toContainText(d("label.cancel"));
  expect(await staff()).toEqual([]);

  // So is the switch, on "חיבורים", which names them too and leads back.
  await page.goto(`/businesses/${id}/integrations`);
  const mode = page.locator("[data-diary-mode]");
  await button(mode, he("Diary.mode.toOwn")).press("Enter");
  const waiting = mode.locator("[data-unchecked]");
  await expect(waiting).toBeFocused();
  await expect(waiting).toContainText(d("label.services", { name: "שירן" }));
  await expect(mode).toHaveAttribute("data-diary-mode", "google");
  await look(page, "switch-refused");
  await waiting.getByRole("link", { name: he("Diary.mode.toDraft") }).press("Enter");
  await expect(cards(page)).toHaveCount(7);

  // "Right" by keyboard: the card goes and the focus moves to the next one.
  await button(page, named("right", "services", "נועה")).press("Enter");
  await expect(cards(page)).toHaveCount(6);
  await expect(cards(page).locator("h3").first()).toBeFocused();

  // Days with no times: the salon's hours fill them in the browser, and nothing is saved before "save".
  await button(page, named("complete", "hours", "נועה")).press("Enter");
  const editor = page.locator("[data-editor]");
  await expect(editor.getByRole("checkbox").first()).toBeFocused();
  await button(editor, d("editor.salon")).press("Enter");
  const monday = editor.getByRole("group", { name: "יום שני" });
  await expect(monday.getByLabel(he("Diary.form.from"), { exact: true })).toHaveValue("09:00");
  await look(page, "hours");
  await button(editor, d("actions.save")).press("Enter");
  await expect(cards(page)).toHaveCount(5);

  await button(page, named("right", "hours", "שירן")).press("Enter");
  await expect(cards(page)).toHaveCount(4);
  await button(page, named("right", "services", "שירן")).press("Enter");
  await expect(cards(page)).toHaveCount(3);

  // Leaving a person out takes their questions with them; the button keeps the focus and offers to put them back.
  await button(page, d("team.outNamed", { name: "דנה" })).press("Enter");
  await expect(cards(page)).toHaveCount(1);
  await expect(button(page, d("team.backNamed", { name: "דנה" }))).toBeFocused();

  await button(page, named("right", "cancel")).press("Enter");
  await expect(cards(page)).toHaveCount(0);
  await expect(page.locator("[data-all-checked]")).toBeFocused();
  await expect(page.locator('[data-rule="cancel_until_minutes"]')).toContainText("48");

  // A template's length is fixed where it stands, and the focus comes back to its button.
  const fix = button(page, named("fix", "length", "צבע שורש"));
  await fix.press("Enter");
  await page.getByLabel(d("editor.minutes"), { exact: true }).fill("100");
  await button(page, d("actions.save")).press("Enter");
  await expect(fix).toBeFocused();
  await expect(page.locator('[data-draft="treatments"]')).toContainText("100");
  await look(page, "checked");
  expect(await staff()).toEqual([]);

  await button(page, d("confirm")).press("Enter");
  const done = page.locator('[data-confirmed="all"]');
  await expect(done).toBeFocused();
  for (const name of ["נועה", "שירן", "תספורת אישה", "צבע שורש"]) {
    await expect(done).toContainText(name);
  }
  await expect(title(page, "titleDone")).toBeVisible();
  await look(page, "confirmed");
  expect((await staff()).sort()).toEqual(["נועה", "שירן"].sort());
  const brain = await callApi<{ services: { name: string; duration_minutes: number | null }[] }>(
    page,
    "GET",
    `${api}/brain`,
  );
  expect(Object.fromEntries(brain.services.map((one) => [one.name, one.duration_minutes]))).toEqual(
    {
      "תספורת אישה": 60,
      "צבע שורש": 100,
      פן: 45,
    },
  );
  expect(await callApi(page, "GET", `${api}/diary/settings`)).toMatchObject({
    mode: "google",
    template: "hair_salon",
    cancel_until_minutes: 2880,
  });

  await page.getByRole("link", { name: d("done.switch") }).press("Enter");
  await button(mode, he("Diary.mode.toOwn")).press("Enter");
  await expect(mode).toHaveAttribute("data-diary-mode", "own");
});

test("a 'no' is remembered, the link still opens a draft, and a deleted one blocks nothing", async ({
  page,
}) => {
  const { id, staff } = await salonAtTheEnd(page, "diarydraftno");
  await page.goto(`/businesses/${id}/setup`);
  await button(page, d("offer.stay")).press("Enter");
  await expect(page.getByText(d("offer.stayed"))).toBeFocused();

  await page.reload();
  await expect(
    page.getByRole("heading", { name: he("Setup.readyStep.missingTitle") }),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: d("offer.title"), exact: true })).toHaveCount(0);

  await page.goto(`/businesses/${id}/integrations`);
  await page.getByRole("link", { name: he("Diary.mode.draft"), exact: true }).press("Enter");
  await expect(page.getByText(d("start.declined"))).toBeVisible();
  await button(page, d("start.button")).press("Enter");
  await expect(cards(page)).toHaveCount(7);

  await button(page, d("discard")).press("Enter");
  const dialog = page.getByRole("dialog", { name: d("discardDialog.title") });
  await expect(button(dialog, d("discardDialog.cancel"))).toBeFocused();
  await button(dialog, d("discardDialog.confirm")).press("Enter");
  await expect(page.getByText(d("start.discarded"))).toBeVisible();
  await expect(title(page, "titleStart")).toBeFocused();
  expect(await staff()).toEqual([]);

  await page.goto(`/businesses/${id}/integrations`);
  const mode = page.locator("[data-diary-mode]");
  await button(mode, he("Diary.mode.toOwn")).press("Enter");
  await expect(mode).toHaveAttribute("data-diary-mode", "own");
});
