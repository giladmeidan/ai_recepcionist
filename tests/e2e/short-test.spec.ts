import { expect, test, type Page } from "@playwright/test";
import { callApi } from "./support/api";
import { expectHebrewRtl } from "./support/auth";
import { newBusiness } from "./support/details";
import { en, he } from "./support/messages";
import { completeCriticalFacts, publishDraft, setHandoff } from "./support/publish";
import { shot } from "./support/shots";

// T369: a small change goes live after a short test. Version 1 is published after a full run that passed
// (`support/publish.ts`). The owner then changes the price, and "פרסום" offers the short test. The worker's scripted
// receptionist always answers 120 ₪ (`support/e2e_worker.py`): with a price of 130 the short test fails and blocks the
// publish; with 120 it passes, and version 2 goes live. A change of a name has no short test, and the screen says why.

const noSidewaysScroll = async (page: Page, where: string) => {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `sideways scroll of ${where}`).toBe(0);
};

test("a changed price: the short test fails, then passes, and the publish", async ({ page }) => {
  test.setTimeout(180_000);
  const id = await newBusiness(page, "shorttest");
  const api = `/v1/businesses/${id}`;
  const service = { name: "תספורת אישה", price_kind: "fixed", duration_minutes: 45 };
  const { id: serviceId } = await callApi<{ id: string }>(page, "POST", `${api}/brain/services`, {
    ...service,
    price_amount: 100,
  });
  const change = (fields: object) =>
    callApi(page, "PUT", `${api}/brain/services/${serviceId}`, { ...service, ...fields });
  await completeCriticalFacts(page, id);
  await setHandoff(page, id, true);
  await publishDraft(page, id);

  const card = page.locator("[data-short]");
  const gate = page.locator('[data-gate="simulation"]');
  const run = page.getByRole("button", { name: he("Simulation.short.run"), exact: true });
  const ended = page.getByRole("status").filter({ hasText: he("Simulation.finished") });

  // 130: offered on "פרסום", with what it tests and what it does not.
  await change({ price_amount: 130 });
  await page.goto(`/businesses/${id}/publish`);
  await expectHebrewRtl(page);
  await expect(card).toHaveAttribute("data-short", "offered");
  await expect(card.getByRole("listitem")).toHaveCount(2); // the price, and a person asked for
  await expect(card).toContainText(he("Simulation.short.notTestedText"));
  await shot(page, "publish-offered-he-1280");
  await page.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(page, "the offer at 390");
  await shot(page, "publish-offered-he-390");
  await page.setViewportSize({ width: 1280, height: 900 });
  await run.focus();
  await page.keyboard.press("Enter");
  await expect(ended).toHaveCount(1, { timeout: 90_000 });
  await expect(gate).toHaveAttribute("data-passed", "false");
  await expect(gate).toContainText(
    he("Publish.gates.simulation.items.simulation_safety_failed", {
      scenario: he("Publish.gates.simulation.scenarios.service"),
    }),
  );
  await expect(card).toHaveCount(0); // its result is what stands here now
  await expect(gate).toContainText(he("Publish.gates.simulation.afterShort")); // and the two ways on

  // Why: on "סימולציה", with the link to the service itself.
  await page.goto(`/businesses/${id}/simulation`);
  const main = page.locator("main");
  await expect(main).toContainText(he("Simulation.short.wasTitle"));
  await expect(page.getByRole("region", { name: he("Simulation.counters.label") })).toContainText(
    "1/2",
  );
  await expect(
    main.getByRole("link", { name: he("Simulation.about.service"), exact: true }),
  ).toHaveAttribute("href", `/businesses/${id}/details/services/${serviceId}`);
  await shot(page, "simulation-short-failed-he-1280");
  await page.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(page, "the short run at 390");
  await shot(page, "simulation-short-failed-he-390");
  await page.goto(`/en/businesses/${id}/simulation`);
  await expect(main).toContainText(en("Simulation.short.wasTitle"));
  await noSidewaysScroll(page, "the English short run at 390");
  await page.setViewportSize({ width: 1280, height: 900 });
  await shot(page, "simulation-short-failed-en-1280");

  // 120: it passes, and the owner publishes it.
  await change({ price_amount: 120 });
  await page.goto(`/businesses/${id}/publish`);
  await run.click();
  await expect(gate).toHaveAttribute("data-passed", "true", { timeout: 90_000 });
  await expect(card).toHaveCount(0);
  await page.getByRole("checkbox", { name: he("Publish.action.confirm") }).check();
  await page.getByRole("button", { name: he("Publish.action.submit", { version: "2" }) }).click();
  await expect(
    page.getByRole("status").filter({ hasText: he("Publish.result.done", { version: "2" }) }),
  ).toHaveCount(1);

  // Another name is not a small change: why, and no button.
  await change({ price_amount: 120, name: "תספורת נשים" });
  await page.goto(`/businesses/${id}/publish`);
  await expect(card).toHaveAttribute("data-short", "refused");
  await expect(card).toContainText(he("Simulation.short.why.other_detail_changed"));
  await expect(run).toHaveCount(0);
  await shot(page, "publish-refused-he-1280");
});
