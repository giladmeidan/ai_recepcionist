import { expect, test, type Page } from "@playwright/test";
import { callApi } from "./support/api";
import { expectHebrewRtl } from "./support/auth";
import { newBusiness } from "./support/details";
import { en, he } from "./support/messages";
import { webUrl } from "./support/ports";
import { completeCriticalFacts, setHandoff } from "./support/publish";
import { shot } from "./support/shots";

// T306: the screen "סימולציה". The owner runs the scenarios that code made from her draft, as text, with the worker's
// scripted receptionist (`support/e2e_worker.py`: right in every scenario, except that the first time the parking
// question is asked it invents a price). She sees the run go, which scenario failed and why, in words; the publish gate
// refuses that draft (a safety check failed, even at 10 of 11); she runs again, everything passes, and she publishes.
// All by the keyboard where it matters: the run, the scenario link and the re-run are plain buttons and links.

const noSidewaysScroll = async (page: Page, where: string) => {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `sideways scroll of ${where}`).toBe(0);
};

test("simulation: a run, a failure and its reason, the gate, a second run, and the publish", async ({
  page,
}) => {
  test.setTimeout(240_000);
  const id = await newBusiness(page, "simulation");
  const api = `/v1/businesses/${id}`;
  await callApi(page, "POST", `${api}/brain/services`, {
    name: "תספורת אישה",
    price_kind: "fixed",
    price_amount: 120,
    duration_minutes: 45,
  });
  await completeCriticalFacts(page, id);
  await setHandoff(page, id, true);
  const simulationUrl = `${webUrl}/businesses/${id}/simulation`;
  const main = page.locator("main");
  const runButton = page.getByRole("button", { name: he("Simulation.run"), exact: true });
  const status = page.getByRole("status");

  // From the sidebar: "סימולציה" sits between the playground and publishing.
  await page.goto(`/businesses/${id}`);
  const sidebar = page.getByRole("navigation", { name: he("Sidebar.navLabel") });
  const names = (await sidebar.getByRole("link").allInnerTexts()).map((name) => name.trim());
  expect(names.indexOf(he("Sidebar.simulation"))).toBe(names.indexOf(he("Sidebar.playground")) + 1);
  expect(names.indexOf(he("Sidebar.publish"))).toBe(names.indexOf(he("Sidebar.simulation")) + 1);
  await sidebar.getByRole("link", { name: he("Sidebar.simulation") }).click();
  await expect(page).toHaveURL(simulationUrl);
  await expectHebrewRtl(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Simulation.title"));
  await expect(sidebar.locator("[aria-current]")).toHaveText(he("Sidebar.simulation"));

  // Never run: what would be played, nothing to count yet, the way to publishing.
  await expect(main).toContainText(he("Simulation.never.title"));
  await expect(
    page.getByRole("list", { name: he("Simulation.list.label") }).getByRole("listitem"),
  ).toHaveCount(11);
  await expect(page.getByRole("link", { name: he("Simulation.toPublish") })).toHaveAttribute(
    "href",
    `/businesses/${id}/publish`,
  );
  await shot(page, "simulation-never-he-1280");

  // The publish gate says no run was made, and takes her here.
  await page.goto(`/businesses/${id}/publish`);
  const gate = page.locator('[data-gate="simulation"]');
  await expect(gate).toContainText(he("Publish.gates.simulation.items.simulation_missing"));
  await gate.getByRole("link", { name: he("Publish.gates.simulation.toSimulation") }).click();
  await expect(page).toHaveURL(simulationUrl);

  // Run with the keyboard: the button is a plain button in the tab order, the mode is a radio group (text is chosen).
  await expect(page.getByRole("radio", { name: he("Simulation.mode.text") })).toBeChecked();
  await runButton.focus();
  await page.keyboard.press("Enter");
  // It is running: the control is off and says why; the counters move; it ends with the words, not only a colour.
  await expect(runButton).toBeDisabled();
  await expect(main).toContainText(he("Simulation.refusal.simulation_running"));
  await expect(status).toHaveText(he("Simulation.finished"), { timeout: 150_000 });
  await expect(runButton).toBeEnabled();
  await expect(page.getByRole("region", { name: he("Simulation.counters.label") })).toContainText(
    "10/11",
  );

  // One scenario failed, and it is shown first: the question that has no information. Its reason is in plain words, from
  // the code and the numbers; it is a safety check, and says what that costs.
  const list = page.getByRole("list", { name: he("Simulation.list.label") });
  const failed = list.getByRole("link").filter({ hasText: he("Simulation.state.failed") });
  await expect(failed).toHaveCount(1);
  const unknown = he("Simulation.scenario.unknownAbout", {
    subject: he("Simulation.unknownTopics.parking"),
  });
  await expect(failed).toContainText(unknown);
  await expect(failed).toContainText(he("Simulation.state.safety"));
  await failed.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(`${simulationUrl}?scenario=unknown`);
  await expect(failed).toHaveAttribute("aria-current", "true");
  await expect(main.getByRole("heading", { level: 2, name: unknown })).toBeVisible();
  const why = page.getByRole("group", { name: he("Simulation.checks.why") });
  await expect(why).toContainText(
    he("Simulation.reason.invented_amount", { turn: "1", amount: "35" }),
  );
  await expect(why).toContainText(he("Simulation.reason.unknown_outcome"));
  await expect(why).toContainText(he("Simulation.checks.safetyNote"));
  // The chat as it was: what the customer wrote, and her answer, on the draft.
  const chat = page.getByRole("region", { name: he("Simulation.detail.transcript") });
  await expect(chat).toContainText("יש חניה ליד העסק?");
  await expect(chat).toContainText("החניה אצלנו עולה 35 ₪ לשעה.");
  await expect(chat).toContainText(he("Simulation.detail.draft"));
  await expectHebrewRtl(page);
  await shot(page, "simulation-failed-he-1280");
  await page.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(page, "the failed run at 390");
  await shot(page, "simulation-failed-he-390");
  await page.setViewportSize({ width: 1280, height: 900 });

  // A passing scenario of the same run: its checks all passed and no reason is shown.
  await list
    .getByRole("link")
    .filter({ hasText: he("Simulation.scenario.language_switch") })
    .click();
  await expect(page).toHaveURL(`${simulationUrl}?scenario=language_switch`);
  await expect(page.getByRole("group", { name: he("Simulation.checks.why") })).toHaveCount(0);
  await expect(
    page
      .getByRole("list", { name: he("Simulation.checks.label") })
      .locator('[data-passed="false"]'),
  ).toHaveCount(0);

  // The gate refuses this draft: 10 of 11 is above the mark, but a safety check failed.
  await page.goto(`/businesses/${id}/publish`);
  await expect(gate).toHaveAttribute("data-passed", "false");
  await expect(gate).toContainText(
    he("Publish.gates.simulation.items.simulation_safety_failed", {
      scenario: he("Publish.gates.simulation.scenarios.unknown"),
    }),
  );
  await expect(
    page.getByRole("checkbox", { name: he("Publish.action.firstConfirm") }),
  ).toBeDisabled();

  // Run again from the failed scenario ("הרצה חוזרת"): the same mode, a new run, and now everything passes.
  await page.goto(`${simulationUrl}?scenario=unknown`);
  await page.getByRole("button", { name: he("Simulation.rerun"), exact: true }).click();
  await expect(main).toContainText(he("Simulation.refusal.simulation_running"));
  await expect(status).toHaveText(he("Simulation.finished"), { timeout: 150_000 });
  await expect(page.getByRole("region", { name: he("Simulation.counters.label") })).toContainText(
    "11/11",
  );
  await expect(
    list.getByRole("link").filter({ hasText: he("Simulation.state.failed") }),
  ).toHaveCount(0);
  await expect(
    main.getByRole("heading", { level: 2, name: he("Simulation.checks.title") }),
  ).toBeVisible();
  await shot(page, "simulation-passed-he-1280");

  // The gate lets it through, and the owner publishes version 1.
  await page.goto(`/businesses/${id}/publish`);
  await expect(page.locator('[data-passed="false"]')).toHaveCount(0);
  await page.getByRole("checkbox", { name: he("Publish.action.firstConfirm") }).check();
  await page.getByRole("button", { name: he("Publish.action.submit", { version: "1" }) }).click();
  await expect(page.getByRole("status").filter({ hasText: /./ })).toHaveText(
    he("Publish.result.done", { version: "1" }),
  );

  // Published, the draft is also a version, and its run still counts for it. A run as WhatsApp delivers it (the other
  // radio, chosen by the keyboard): the same scenarios, the run says how it was made, and nothing of hers is a greeting.
  await page.goto(simulationUrl);
  await expect(main).toContainText(he("Simulation.detail.draft"));
  await page.getByRole("radio", { name: he("Simulation.mode.text") }).focus();
  await page.keyboard.press("ArrowLeft");
  await expect(page.getByRole("radio", { name: he("Simulation.mode.whatsapp") })).toBeChecked();
  await runButton.focus();
  await page.keyboard.press("Enter");
  await expect(status).toHaveText(he("Simulation.finished"), { timeout: 150_000 });
  await list
    .getByRole("link")
    .filter({ hasText: he("Simulation.scenario.language_switch") })
    .click();
  await expect(page).toHaveURL(`${simulationUrl}?scenario=language_switch`);
  await expect(main).toContainText(he("Simulation.detail.runMode.whatsapp"));
  await expect(
    page.getByRole("region", { name: he("Simulation.detail.transcript") }),
  ).not.toContainText("שלום, אני המזכירה הדיגיטלית");
  await shot(page, "simulation-whatsapp-he-1280");

  // The same screen in English, in the opposite direction.
  await page.goto(`/en/businesses/${id}/simulation?scenario=language_switch`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(en("Simulation.title"));
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  // The button inside a scenario names all of them, the longer words still inside a phone's width (T345).
  await page.setViewportSize({ width: 390, height: 900 });
  await expect(
    page.getByRole("button", { name: en("Simulation.rerun"), exact: true }),
  ).toBeVisible();
  await noSidewaysScroll(page, "the English scenario at 390");
});
