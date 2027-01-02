import { expect, test, type Locator, type Page } from "@playwright/test";
import { setDiaryMode } from "./support/admin-sql";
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

// From "חיבורים" to the page of the switch, and the press there. With nothing ahead there is nothing to choose.
async function switchToOwn(page: Page) {
  await page.getByRole("link", { name: he("Diary.mode.toOwn"), exact: true }).press("Enter");
  await button(page, he("Diary.switch.own.press")).press("Enter");
}

// The server action a press sends is held until `answer` is called, and then gets no answer.
async function loseThePress(page: Page, path: string) {
  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route(`**${path}`, async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    await held;
    await route.abort();
  });
  return async () => {
    answer();
    await page.unrouteAll({ behavior: "wait" });
  };
}

// The buttons and links of the page that run past the screen or cut their words, on the narrowest phones in English.
async function cut(page: Page) {
  const found: string[] = [];
  for (const width of [320, 360]) {
    await page.setViewportSize({ width, height: 900 });
    found.push(
      ...(await page.locator("main").evaluate((main) =>
        Array.from(main.querySelectorAll<HTMLElement>("button, a"))
          .filter((one) => {
            const box = one.getBoundingClientRect();
            return (
              box.width > 0 &&
              (box.right > window.innerWidth + 1 ||
                box.left < -1 ||
                one.scrollWidth > one.clientWidth + 1)
            );
          })
          .map((one) => `${window.innerWidth}: ${one.textContent}`),
      )),
    );
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  return found;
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

  // The reading can take a minute: the card says so and nothing can be pressed. An answer that never comes is said,
  // and the focus is back on the button, which is safe to press again.
  const answer = await loseThePress(page, `/businesses/${id}/setup`);
  await button(offer, d("offer.show")).press("Enter");
  await expect(offer.getByRole("status").filter({ hasText: d("start.waiting") })).toBeVisible();
  await expect(button(offer, d("offer.show"))).toBeDisabled();
  await expect(button(offer, d("offer.stay"))).toBeDisabled();
  await answer();
  await expect(offer.getByRole("alert").filter({ hasText: d("start.lost") })).toBeVisible();
  await expect(button(offer, d("offer.show"))).toBeFocused();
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

  // In English, on the narrowest phones, every button keeps its words.
  await page.goto(`/en/businesses/${id}/diary/draft`);
  await page.getByRole("button", { name: "Complete: days and hours of נועה" }).press("Enter");
  await expect(page.locator("[data-editor]")).toBeVisible();
  expect(await cut(page)).toEqual([]);
  await page.goto(`/businesses/${id}/diary/draft`);

  // Confirming is refused while items wait, and they are named.
  await button(page, d("confirm")).press("Enter");
  const blocked = page.locator("[data-blocked]");
  await expect(blocked).toBeFocused();
  await expect(blocked).toContainText(d("label.hours", { name: "נועה" }));
  await expect(blocked).toContainText(d("label.cancel"));
  expect(await staff()).toEqual([]);

  // So is the switch, opened from "חיבורים", which names them too and leads back.
  await page.goto(`/businesses/${id}/integrations`);
  const mode = page.locator("[data-diary-mode]");
  // The link says how much waits.
  await expect(mode.getByRole("link", { name: /טיוטה מחכה: 7 / })).toBeVisible();
  // No button to press there while something is unchecked.
  await page.getByRole("link", { name: he("Diary.mode.toOwn"), exact: true }).press("Enter");
  const waiting = page.locator('[data-notice="unchecked"]');
  await expect(waiting).toContainText(d("label.services", { name: "שירן" }));
  await look(page, "switch-refused");
  await waiting.getByRole("link", { name: he("Diary.mode.toDraft") }).press("Enter");
  await expect(cards(page)).toHaveCount(7);

  // "Right" by keyboard. With no answer the focus stays on the button; then the card goes, and the focus moves to the
  // card now in its place, not back to the first.
  const card = (kind: string, name: string) =>
    cards(page).filter({ has: page.getByRole("button", { name: named("fix", kind, name) }) });
  const heading = (key: string, name = "") =>
    page.getByRole("heading", { level: 3, name: d(`question.${key}`, { name }), exact: true });
  const services = button(page, named("right", "services", "נועה"));
  const unanswered = await loseThePress(page, `/businesses/${id}/diary/draft`);
  await services.press("Enter");
  await expect(services).toBeDisabled();
  await unanswered();
  await expect(card("services", "נועה")).toContainText(he("Diary.results.unavailable"));
  await expect(services).toBeFocused();
  await services.press("Enter");
  await expect(cards(page)).toHaveCount(6);
  await expect(heading("hours", "שירן")).toBeFocused();

  // The last card answered: the focus moves to the one before it.
  await button(page, named("right", "cancel")).press("Enter");
  await expect(cards(page)).toHaveCount(5);
  await expect(heading("services", "שירן")).toBeFocused();

  // Days with no times: the salon's hours fill them in the browser, and nothing is saved before "save".
  await button(page, named("complete", "hours", "נועה")).press("Enter");
  const editor = page.locator("[data-editor]");
  await expect(editor.getByRole("checkbox").first()).toBeFocused();
  await button(editor, d("editor.salon")).press("Enter");
  const monday = editor.getByRole("group", { name: "יום שני" });
  await expect(monday.getByLabel(he("Diary.form.from"), { exact: true })).toHaveValue("09:00");
  await look(page, "hours");
  await button(editor, d("actions.save")).press("Enter");
  await expect(cards(page)).toHaveCount(4);
  await expect(heading("hours", "שירן")).toBeFocused();

  // Treatments nobody told of are ticked by hand, and saved as the owner's.
  await button(page, named("fill", "services", "דנה")).press("Enter");
  await editor.getByRole("checkbox", { name: "פן" }).press("Space");
  await button(editor, d("actions.save")).press("Enter");
  await expect(cards(page)).toHaveCount(3);
  await expect(heading("hours", "שירן")).toBeFocused();
  const { draft } = await callApi<{
    draft: {
      people: { name: string; services: { source: string; value: string[] } | null }[];
      treatments: { service_id: string; name: string }[];
    };
  }>(page, "GET", `${api}/diary/draft`);
  expect(draft.people.find((one) => one.name === "דנה")?.services).toMatchObject({
    source: "owner",
    value: [draft.treatments.find((one) => one.name === "פן")?.service_id],
  });

  // Leaving a person out from one of their cards takes all their questions.
  const outDana = d("team.outNamed", { name: "דנה" });
  const team = page.locator('[data-draft="team"]');
  await button(cards(page).first(), outDana).press("Enter");
  await expect(cards(page)).toHaveCount(2);
  await expect(heading("hours", "שירן")).toBeFocused();

  // In the team the button keeps the focus: it puts them back, and leaves them out again.
  const back = button(team, d("team.backNamed", { name: "דנה" }));
  await back.press("Enter");
  await expect(cards(page)).toHaveCount(3);
  await expect(button(team, outDana)).toBeFocused();
  await button(team, outDana).press("Enter");
  await expect(cards(page)).toHaveCount(2);
  await expect(back).toBeFocused();

  await button(page, named("right", "hours", "שירן")).press("Enter");
  await expect(cards(page)).toHaveCount(1);
  await button(page, named("right", "services", "שירן")).press("Enter");
  await expect(cards(page)).toHaveCount(0);
  await expect(page.locator("[data-all-checked]")).toBeFocused();

  // The cancel limit is edited in hours and kept in minutes.
  const limit = button(page, named("fix", "cancel"));
  await limit.press("Enter");
  const hours = page.getByLabel(d("editor.cancel"), { exact: true });
  await expect(hours).toHaveValue("48");
  await hours.fill("36");
  await button(editor, d("actions.save")).press("Enter");
  await expect(limit).toBeFocused();
  await expect(page.locator('[data-rule="cancel_until_minutes"]')).toContainText("36");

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
    cancel_until_minutes: 2160,
  });

  await page.goto(`/en/businesses/${id}/diary/draft`);
  await expect(page.locator('[data-draft="done"]')).toBeVisible();
  expect(await cut(page)).toEqual([]);
  await page.goto(`/en/businesses/${id}/integrations`);
  await expect(page.locator("[data-diary-mode]")).toBeVisible();
  expect(await cut(page)).toEqual([]);

  await page.goto(`/businesses/${id}/diary/draft`);
  await page.getByRole("link", { name: d("done.switch") }).press("Enter");
  await expect(mode.getByRole("link", { name: he("Diary.mode.draftDone") })).toBeVisible();
  await switchToOwn(page);
  await expect(page.locator('[data-done="own"]')).toBeVisible();
});

test("a 'no' from a page older than the draft leaves it, and leads to it", async ({ page }) => {
  const { id, api } = await salonAtTheEnd(page, "diarydraftold");
  await page.goto(`/businesses/${id}/setup`);
  const stay = button(page, d("offer.stay"));
  await expect(stay).toBeVisible();
  await callApi(page, "POST", `${api}/diary/draft`, { template: null, lengths: [] });
  await stay.press("Enter");
  await expect(page.getByText(d("offer.drafted"))).toBeFocused();
  await expect(page.getByText(d("offer.stayed"))).toHaveCount(0);
  await page.getByRole("link", { name: d("offer.open") }).press("Enter");
  // The seven questions, and the two lengths that a draft made with no template asks for.
  await expect(cards(page)).toHaveCount(9);
});

test("a 'no' is remembered, the link still opens a draft, and a deleted one blocks nothing", async ({
  page,
}) => {
  const { id, api, staff } = await salonAtTheEnd(page, "diarydraftno");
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

  // The team told by hand: the deleted draft does not stand in the way of the switch.
  const { services } = await callApi<{ services: { id: string; name: string }[] }>(
    page,
    "GET",
    `${api}/brain`,
  );
  await callApi(page, "POST", `${api}/diary/staff`, {
    name: "נועה",
    service_ids: services.filter((one) => one.name === "פן").map((one) => one.id),
    hours: [{ weekday: 0, starts_at: "09:00", ends_at: "17:00" }],
  });
  await page.goto(`/businesses/${id}/integrations`);
  await switchToOwn(page);
  await expect(page.locator('[data-done="own"]')).toBeVisible();
});

test("with our diary already on and nobody in it, the staff screen leads to the draft that fills it in", async ({
  page,
}) => {
  const { id, api, staff } = await salonAtTheEnd(page, "diarydraftown");
  setDiaryMode(id, "own");
  const fill = page.locator("[data-fill]");

  await page.goto(`/en/businesses/${id}/diary/staff`);
  await expect(fill).toBeVisible();
  expect(await cut(page)).toEqual([]);
  await page.goto(`/businesses/${id}/diary/staff`);
  await expect(fill).toHaveText(he("Diary.fill"));
  await look(page, "staff-link");
  await fill.press("Enter");
  await expect(title(page, "titleStart")).toBeVisible();
  await button(page, d("start.button")).press("Enter");
  await expect(cards(page)).toHaveCount(7);

  // Half done: the staff screen leads back to it.
  await page.goto(`/businesses/${id}/diary/staff`);
  await expect(fill).toHaveText(he("Diary.mode.toDraft"));
  await fill.press("Enter");

  const { draft } = await callApi<{ draft: { open_items: { id: string; kind: string }[] } }>(
    page,
    "GET",
    `${api}/diary/draft`,
  );
  const { services } = await callApi<{ services: { id: string }[] }>(page, "GET", `${api}/brain`);
  const values: Record<string, object> = {
    hours: { hours: [{ weekday: 1, starts_at: "09:00", ends_at: "17:00" }] },
    services: { service_ids: [services[0]!.id] },
    cancel: { minutes: 1440 },
    length: { minutes: 45 },
  };
  for (const item of draft.open_items) {
    await callApi(page, "PUT", `${api}/diary/draft/items/${item.id}`, values[item.kind]);
  }
  await page.reload();
  await button(page, d("confirm")).press("Enter");
  await expect(page.locator('[data-confirmed="all"]')).toBeFocused();
  expect((await staff()).sort()).toEqual(["דנה", "נועה", "שירן"].sort());
  expect(await callApi(page, "GET", `${api}/diary/settings`)).toMatchObject({ mode: "own" });

  await page.goto(`/businesses/${id}/diary/staff`);
  await expect(page.locator("[aria-pressed]", { hasText: "שירן" })).toBeVisible();
  await expect(fill).toHaveCount(0);
});
