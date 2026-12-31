import { expect, test, type Page } from "@playwright/test";
import { calendarNeedsReconnect, connectCalendar } from "./support/admin-sql";
import { callApi } from "./support/api";
import { newBusiness } from "./support/details";
import { en, he } from "./support/messages";
import { webUrl } from "./support/ports";
import { completeCriticalFacts, publishDraft, simulateDraft } from "./support/publish";
import { shot } from "./support/shots";

// T365: the go-live checklist in a real browser. A new business has it on "סקירה" with one next step; the owner answers by
// keyboard whether she books, and the calendar becomes a step or not; the setup's last chapter shows the same steps in
// the same states, and follows what was done in another tab; each open step leads to its page; after the publish
// "סקירה" has no checklist.

test.setTimeout(240_000);

const g = (key: string) => he(`GoLive.${key}`);

const steps = (page: Page) =>
  page
    .locator("[data-go-live] li[data-step]")
    .evaluateAll((rows) =>
      rows.map((row) => `${row.getAttribute("data-step")}:${row.getAttribute("data-state")}`),
    );
const step = (page: Page, id: string) => page.locator(`[data-step="${id}"]`);

async function noSidewaysScroll(page: Page, where: string) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `sideways scroll of ${where}`).toBe(0);
}

// To the setup's last chapter, through the API.
async function toLastChapter(page: Page, id: string) {
  const api = `/v1/businesses/${id}/onboarding/session`;
  await callApi(page, "POST", api);
  await callApi(page, "POST", `${api}/sources`, { has_sources: false });
  for (let i = 0; i < 8; i += 1) {
    const { chapter } = await callApi<{ chapter: string }>(page, "GET", api);
    if (chapter === "ready") return;
    const { next_chapter } = await callApi<{ next_chapter: string }>(
      page,
      "GET",
      `/v1/businesses/${id}/onboarding-status`,
    );
    await callApi(page, "POST", `${api}/state`, {
      from_chapter: chapter,
      to_chapter: next_chapter,
    });
  }
  throw new Error("the setup did not reach its last chapter");
}

test("go-live: from a new business to the first publish, on סקירה and in the setup", async ({
  page,
}) => {
  const id = await newBusiness(page, "golive");
  const api = `/v1/businesses/${id}`;
  const books = async () =>
    (await callApi<{ configuration: { book: boolean } | null }>(page, "GET", `${api}/brain`))
      .configuration?.book ?? null;

  // ---- new: nothing done, one next step --------------------------------------------------------------------------
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/businesses/${id}`);
  await expect
    .poll(() => steps(page))
    .toEqual(["brain:open", "booking:open", "whatsapp:open", "simulation:open", "publish:open"]);
  await expect(page.locator("main a.bg-primary")).toHaveText(he("Dashboard.setupStart"));
  await expect(page.locator("main a.bg-primary")).toHaveAttribute(
    "href",
    `/businesses/${id}/setup`,
  );
  await shot(page, "overview-new-he-1440");

  // ---- "yes", by keyboard: the calendar is a step, the focus stays on this one ------------------------------------
  await step(page, "booking")
    .getByRole("button", { name: g("booking.yes") })
    .press("Enter");
  await expect(step(page, "booking")).toHaveAttribute("data-state", "done");
  await expect(step(page, "booking")).toContainText(g("booking.on"));
  await expect(step(page, "booking").getByRole("heading")).toBeFocused();
  // This run's businesses book in a local demo calendar.
  await expect(step(page, "calendar")).toHaveAttribute("data-state", "done");
  expect(await books()).toBe(true);
  await page.reload();
  await expect(step(page, "booking").getByRole("button")).toHaveCount(0);
  await expect(step(page, "booking").getByRole("link")).toHaveAttribute(
    "href",
    `/businesses/${id}/receptionist`,
  );

  // A calendar that needs reconnecting is a step with the way to it.
  connectCalendar(id);
  calendarNeedsReconnect(id);
  await page.reload();
  await expect(step(page, "calendar")).toHaveAttribute("data-state", "open");
  await step(page, "calendar").getByRole("link").click();
  await expect(page).toHaveURL(`${webUrl}/businesses/${id}/integrations`);

  // ---- the setup's last chapter: the same steps in the same states ------------------------------------------------
  await toLastChapter(page, id);
  await page.goto(`/businesses/${id}`);
  const onOverview = await steps(page);
  expect(onOverview).toHaveLength(6);
  await page.goto(`/businesses/${id}/setup`);
  await expect.poll(() => steps(page)).toEqual(onOverview);
  // The missing details are on this page: the step leads to them.
  await step(page, "brain")
    .getByRole("link", { name: g("brain.toList") })
    .click();
  await expect(page.locator("#setup-missing")).toBeInViewport();

  // Done elsewhere: seen when the tab is seen again.
  await callApi(page, "POST", `${api}/brain/services`, {
    name: "תספורת אישה",
    price_kind: "fixed",
    price_amount: 120,
    duration_minutes: 45,
  });
  await completeCriticalFacts(page, id);
  await callApi(page, "POST", `${api}/channels/whatsapp/connect`, {
    phone_number_id: `${Date.now()}`,
    access_token: "fake-token",
  });
  // An important one ("חשוב") that the list below still misses.
  const important = page
    .locator("#setup-missing li")
    .filter({ hasText: he("Setup.panel.critical") });
  await expect(important.first()).toBeVisible();
  const seenAgain = () =>
    page.evaluate(() => void document.dispatchEvent(new Event("visibilitychange")));
  await seenAgain();
  await expect
    .poll(() => steps(page))
    .toEqual([
      "brain:done",
      "booking:done",
      "calendar:open",
      "whatsapp:done",
      "simulation:open",
      "publish:open",
    ]);

  // The list below was read again with it. The words about handing over are the settings' own, and stay.
  await expect(important).toHaveCount(0);

  // ---- both languages, both widths ----------------------------------------------------------------------------------
  for (const width of [375, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    for (const [prefix, title] of [
      ["", g("title")],
      ["/en", en("GoLive.title")],
    ]) {
      for (const path of ["", "/setup"]) {
        await page.goto(`${webUrl}${prefix}/businesses/${id}${path}`);
        await expect(page.getByRole("heading", { name: title!, exact: true })).toBeVisible();
        await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
        await noSidewaysScroll(page, `${prefix || "/he"}${path} at ${width}`);
        await shot(
          page,
          `${path === "" ? "overview" : "setup"}-half-${prefix === "" ? "he" : "en"}-${width}`,
        );
      }
    }
  }

  // ---- a check that gets no answer keeps what was read, and says so; again, and it goes ------------------------------
  await page.goto(`/businesses/${id}/setup`);
  await expect(step(page, "brain")).toBeVisible();
  const setup = `**/businesses/${id}/setup`;
  await page.route(setup, (route) =>
    route.request().method() === "POST" ? route.abort() : route.continue(),
  );
  await seenAgain();
  const failed = page.getByRole("alert").filter({ hasText: g("failed") });
  await expect(failed).toBeVisible();
  await expect(step(page, "brain")).toBeVisible();
  await page.unroute(setup);
  await failed.getByRole("button", { name: g("again") }).click();
  await expect(failed).toHaveCount(0);

  // ---- published: "סקירה" is the daily page, and the setup's checklist says so ----------------------------------------
  await callApi(page, "DELETE", `${api}/integrations/google-calendar`);
  simulateDraft(id);
  await seenAgain();
  await expect(step(page, "simulation")).toHaveAttribute("data-state", "done");
  await expect(step(page, "publish")).toContainText(g("publish.ready"));
  await expect(page.locator("[data-go-live] a.bg-primary")).toHaveAttribute(
    "href",
    `/businesses/${id}/publish`,
  );
  await publishDraft(page, id);
  await seenAgain();
  await expect(step(page, "publish")).toHaveAttribute("data-state", "done");
  await page.goto(`/businesses/${id}`);
  await expect(page.getByText(he("Dashboard.status.live"))).toBeVisible();
  await expect(page.locator("[data-go-live]")).toHaveCount(0);
});

test("go-live: 'no' leaves booking off and no calendar step, and a lost answer can be pressed again", async ({
  page,
}) => {
  const id = await newBusiness(page, "goliveno");
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto(`/businesses/${id}`);
  const no = step(page, "booking").getByRole("button", { name: g("booking.no") });
  await expect(no).toBeVisible();
  await shot(page, "overview-new-he-375");

  const overview = `**/businesses/${id}`;
  await page.route(overview, (route) =>
    route.request().method() === "POST" ? route.abort() : route.continue(),
  );
  await no.press("Enter");
  await expect(step(page, "booking").getByRole("alert")).toHaveText(
    he("Diary.results.unavailable"),
  );
  await expect(no).toBeFocused();
  await page.unroute(overview);

  // An answer that was saved while its reply was lost: the page shows what is stored, not the question again.
  await page.route(overview, async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    await route.fetch();
    await route.abort();
  });
  await no.press("Enter");
  await expect(step(page, "booking")).toContainText(g("booking.off"));
  await expect(step(page, "booking").getByRole("heading")).toBeFocused();
  await expect(step(page, "calendar")).toHaveCount(0);
  await page.unroute(overview);
  const { configuration } = await callApi<{ configuration: { book: boolean; handoff: boolean } }>(
    page,
    "GET",
    `/v1/businesses/${id}/brain`,
  );
  expect(configuration).toMatchObject({ book: false, handoff: true });
});
