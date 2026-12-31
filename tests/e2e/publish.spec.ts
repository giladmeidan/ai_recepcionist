import { expect, test, type Page } from "@playwright/test";
import { runBusinessSql } from "./support/admin-sql";
import { callApi } from "./support/api";
import { expectHebrewRtl } from "./support/auth";
import { newBusiness } from "./support/details";
import { en, he } from "./support/messages";
import { webUrl } from "./support/ports";
import { completeCriticalFacts, setHandoff, simulateDraft } from "./support/publish";
import { shot } from "./support/shots";
import { suggestFacts } from "./support/suggestions";

// T307: publishing through the gates, on the screen "פרסום". The owner sees why a draft cannot go out, what it would
// change and who published what; ticks a box that belongs to the draft she read; a draft that changed under her is
// refused and shown again; a version is restored from the history, in a dialog that cannot be dismissed while it runs.

const noSidewaysScroll = async (page: Page, where: string) => {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `sideways scroll of ${where}`).toBe(0);
};

// The newest run of a business made not to have ended (one scenario more than has a result), its results passed or
// failed; and then to end. Set in the database: the real run is the worker's, with a model.
const runGoesOn = (id: string, passed: boolean) =>
  runBusinessSql(
    `update public.simulation_runs set scenario_count = scenario_count + 1 where business_id = '${id}'; ` +
      `update public.simulation_results set passed = ${passed} where business_id = '${id}'`,
  );
const runEnds = (id: string) =>
  runBusinessSql(
    `update public.simulation_runs set scenario_count = scenario_count - 1 where business_id = '${id}'`,
  );

test("publish: the gates, the first version, the changes, a draft that changed, and the restore", async ({
  page,
}) => {
  // Two running simulations are waited for on top of the journey, at 3 seconds a read.
  test.setTimeout(90_000);
  const id = await newBusiness(page, "publish");
  const api = `/v1/businesses/${id}`;
  const publishUrl = `${webUrl}/businesses/${id}/publish`;
  // The defaults hand over (T301), so the handoff gate passes on an empty draft: the owner switches it off to see it fail.
  await setHandoff(page, id, false);

  // From the sidebar: "פרסום" is the last item of its group, and the current one on the page.
  await page.goto(`/businesses/${id}`);
  const sidebar = page.getByRole("navigation", { name: he("Sidebar.navLabel") });
  const links = await sidebar.getByRole("link").allInnerTexts();
  const group = links.map((name) => name.trim());
  // T306: the simulation sits between the playground and publishing.
  expect(group.indexOf(he("Sidebar.publish"))).toBe(group.indexOf(he("Sidebar.simulation")) + 1);
  await sidebar.getByRole("link", { name: he("Sidebar.publish") }).click();
  await expect(page).toHaveURL(publishUrl);
  await expectHebrewRtl(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Publish.title"));
  await expect(sidebar.locator("[aria-current]")).toHaveText(he("Sidebar.publish"));

  const main = page.locator("main");
  const gate = (name: string) => page.locator(`[data-gate="${name}"]`);
  const approve = page.getByRole("checkbox", { name: he("Publish.action.firstConfirm") });
  const confirm = page.getByRole("checkbox", { name: he("Publish.action.confirm") });
  const submit = (version: number) =>
    page.getByRole("button", { name: he("Publish.action.submit", { version: String(version) }) });
  const result = page.getByRole("status").filter({ hasText: /./ });

  // Nothing there yet: every gate that needs something says what, with a link to where it is put right; the box and
  // the button cannot be used; the changes say this is the first version.
  await expect(main).toContainText(he("Publish.never"));
  await expect(main).toContainText(he("Publish.changes.first"));
  await expect(gate("document")).toContainText(he("Publish.gates.document.no_services"));
  await expect(gate("document")).toContainText(he("Publish.gates.document.no_weekly_hours"));
  await expect(gate("critical_facts")).toContainText(he("Catalog.location.phone.label"));
  await expect(gate("handoff")).toContainText(he("Publish.gates.handoff.items.handoff_off"));
  await expect(gate("critical_conflicts")).toHaveAttribute("data-passed", "true");
  // No simulation was ever run: the gate says so and links to the screen where it is run (T306).
  await expect(gate("simulation")).toContainText(
    he("Publish.gates.simulation.items.simulation_missing"),
  );
  await expect(
    gate("simulation").getByRole("link", { name: he("Publish.gates.simulation.toSimulation") }),
  ).toHaveAttribute("href", `/businesses/${id}/simulation`);
  await expect(
    gate("document").getByRole("link", { name: he("Publish.gates.document.toHours") }),
  ).toHaveAttribute("href", `/businesses/${id}/details/hours`);
  await expect(
    gate("handoff").getByRole("link", { name: he("Publish.gates.handoff.toSettings") }),
  ).toHaveAttribute("href", `/businesses/${id}/receptionist#receptionist-permissions`);
  await expect(approve).toBeDisabled();
  await expect(submit(1)).toBeDisabled();
  await expect(submit(1)).toHaveAccessibleDescription(he("Publish.action.blocked"));
  await expect(main).toContainText(he("Publish.action.blocked"));
  // Nothing is live, so there is no test chat to offer (it would only lead back here).
  await expect(main.getByRole("link", { name: he("Publish.action.try"), exact: true })).toHaveCount(
    0,
  );
  await shot(page, "publish-blocked-he-1280");
  await page.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(page, "the blocked draft at 390");
  await shot(page, "publish-blocked-he-390");
  await page.setViewportSize({ width: 1280, height: 900 });

  // A service with a price and the rest of the critical facts: every gate passes, and still the button waits for the
  // box, which takes the keyboard (Space on the box, Tab, Enter on the button).
  const { id: serviceId } = await callApi<{ id: string }>(page, "POST", `${api}/brain/services`, {
    name: "תספורת אישה",
    price_kind: "fixed",
    price_amount: 120,
    duration_minutes: 45,
  });
  await completeCriticalFacts(page, id);
  await setHandoff(page, id, true);
  await page.reload();
  // Every other gate passes and the one left is the simulation: it blocks until the draft was played.
  await expect(main).toContainText(he("Publish.gates.summary", { passed: "6", total: "7" }));
  await expect(page.locator('[data-passed="false"]')).toHaveCount(1);
  await expect(gate("simulation")).toHaveAttribute("data-passed", "false");
  // No WhatsApp number is connected, so its gate (T318) passes.
  await expect(gate("whatsapp")).toHaveAttribute("data-passed", "true");
  await expect(approve).toBeDisabled();
  // While a simulation runs, the condition says so, not that it failed; the open page shows its end by itself
  // (T363), here a failed one and then a passed one. The mark on the page proves it was not loaded again.
  const badge = (name: string) => gate("simulation").getByText(name, { exact: true });
  const said = page.getByRole("status").filter({ hasText: he("Simulation.finished") });
  const stillThisPage = () => page.evaluate(() => "t363" in window);
  simulateDraft(id);
  for (const passed of [false, true]) {
    runGoesOn(id, passed);
    await page.reload();
    await expect(badge(he("Publish.gates.running"))).toBeVisible();
    await expect(badge(he("Publish.gates.failed"))).toHaveCount(0);
    await expect(gate("simulation")).toContainText(
      he("Publish.gates.simulation.items.simulation_running"),
    );
    await expect(said).toHaveCount(0);
    await page.evaluate(() => Object.assign(window, { t363: true }));
    runEnds(id);
    await expect(said).toBeVisible({ timeout: 10_000 });
    await expect(badge(he(passed ? "Publish.gates.passed" : "Publish.gates.failed"))).toBeVisible();
    expect(await stillThisPage()).toBe(true);
  }
  await expect(main).toContainText(he("Publish.gates.summary", { passed: "7", total: "7" }));
  await expect(page.locator('[data-passed="false"]')).toHaveCount(0);
  await expect(submit(1)).toBeDisabled();
  await approve.focus();
  await page.keyboard.press("Space");
  await expect(approve).toBeChecked();
  await expect(submit(1)).toBeEnabled();
  await page.keyboard.press("Tab");
  await expect(submit(1)).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(result).toHaveText(he("Publish.result.done", { version: "1" }));

  // Published: the live version is the new one, what was said has the focus of the button that left, and with
  // nothing left to publish (T363) there is one line and no condition, change, box or button. The history says who,
  // and the try-out link is there.
  await expect(
    result.filter({ hasText: he("Publish.result.done", { version: "1" }) }),
  ).toBeFocused();
  await expect(main).toContainText(he("Publish.liveVersion", { version: "1" }));
  await expect(main).toContainText(he("Publish.nothingWaiting", { version: "1" }));
  await expect(page.locator("[data-gate]")).toHaveCount(0);
  await expect(page.locator('section[aria-labelledby="publish-changes"]')).toHaveCount(0);
  await expect(confirm).toHaveCount(0);
  await expect(submit(2)).toHaveCount(0);
  const history = page.locator('section[aria-labelledby="publish-history"]');
  await expect(history.locator('tr[data-version="1"]')).toContainText(he("Publish.history.you"));
  await expect(history.getByRole("button")).toHaveCount(0);
  await expect(
    main.getByRole("link", { name: he("Publish.action.try"), exact: true }),
  ).toHaveAttribute("href", `/businesses/${id}/playground`);
  await shot(page, "publish-done-he-1280");

  // A price, a question and a shorter reply: rows with what they were and what they become.
  await callApi(page, "PUT", `${api}/brain/services/${serviceId}`, {
    name: "תספורת אישה",
    price_kind: "fixed",
    price_amount: 140,
    duration_minutes: 45,
  });
  await callApi(page, "POST", `${api}/brain/faqs`, { question: "יש חניה?", answer: "כן, ברחוב." });
  await callApi(page, "PUT", `${api}/brain/preferences`, {
    handoff_rules: "מעבירים לבעלת העסק",
    reply_length: "short",
    languages: ["he"],
  });
  simulateDraft(id);
  await page.reload();
  const changes = page.locator('section[aria-labelledby="publish-changes"]');
  const row = (item: string) => changes.getByRole("row").filter({ hasText: item });
  // A row is a field that differs: the price, the question and its answer, the reply length.
  await expect(changes).toContainText("4 שינויים");
  await expect(row("תספורת אישה")).toContainText(he("Publish.changes.kinds.changed"));
  await expect(row("תספורת אישה")).toContainText(he("Publish.changes.fields.price_amount"));
  await expect(row("תספורת אישה")).toContainText(/120/);
  await expect(row("תספורת אישה")).toContainText(/140/);
  await expect(row("יש חניה?")).toHaveCount(2);
  await expect(row("יש חניה?").first()).toContainText(he("Publish.changes.kinds.added"));
  await expect(row(he("Publish.changes.fields.reply_length"))).toContainText(
    he("Publish.changes.values.short"),
  );
  await shot(page, "publish-changes-he-1280");
  await page.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(page, "the changes at 390");
  // A phone draws one card a change: before and after are under each other, inside the screen.
  const cards = changes.locator("li[data-kind]");
  await expect(cards).toHaveCount(4);
  await expect(cards.first()).toContainText(he("Publish.changes.before"));
  await expect(cards.first()).toContainText(he("Publish.changes.after"));
  await expect(changes.getByRole("table")).toBeHidden();
  await shot(page, "publish-changes-he-390");
  await page.setViewportSize({ width: 1280, height: 900 });

  // The owner reads this draft and ticks; then the price changes again, behind her back. Her publish carries the hash
  // of the draft she read, so it is refused, nothing is written, and the page shows the draft as it is now, unticked.
  await confirm.check();
  await callApi(page, "PUT", `${api}/brain/services/${serviceId}`, {
    name: "תספורת אישה",
    price_kind: "fixed",
    price_amount: 150,
    duration_minutes: 45,
  });
  await submit(2).click();
  await expect(page.getByRole("alert").filter({ hasText: /./ })).toHaveText(
    he("Publish.result.changed"),
  );
  await expect(row("תספורת אישה")).toContainText(/150/);
  await expect(confirm).not.toBeChecked();
  await expect(submit(2)).toBeDisabled();
  await expect(main).toContainText(he("Publish.liveVersion", { version: "1" }));
  // The draft changed since it was played: the gate says so, and a new simulation lets it through.
  await expect(gate("simulation")).toContainText(
    he("Publish.gates.simulation.items.simulation_stale"),
  );
  simulateDraft(id);
  await page.reload();

  // Ticked again, it publishes version 2.
  await confirm.check();
  await submit(2).click();
  await expect(
    result.filter({ hasText: he("Publish.result.done", { version: "2" }) }),
  ).toBeVisible();
  await expect(history.getByRole("row")).toHaveCount(3);
  // The same history at 390 px: a card a version, the restore as wide as the card and inside the screen.
  await page.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(page, "the history at 390");
  const phoneRestore = history.locator('li[data-version="1"]').getByRole("button");
  await expect(phoneRestore).toBeVisible();
  const where = await phoneRestore.boundingBox();
  expect(where!.x).toBeGreaterThanOrEqual(0);
  expect(where!.x + where!.width).toBeLessThanOrEqual(390);
  await shot(page, "publish-history-he-390");
  await page.setViewportSize({ width: 1280, height: 900 });

  // The history: version 2 is live; version 1 can be restored. The dialog asks first, and Escape closes it.
  const restore = history.getByRole("button", {
    name: he("Publish.history.restoreOf", { version: "1" }),
  });
  const dialog = page.getByRole("dialog", {
    name: he("Publish.history.dialogTitle", { version: "1" }),
  });
  await restore.click();
  await expect(dialog).toBeVisible();
  // The focus starts on "not now", so Enter does not restore.
  await expect(dialog.getByRole("button", { name: he("Publish.history.cancel") })).toBeFocused();
  await shot(page, "publish-history-dialog-he-1280", false);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(main).toContainText(he("Publish.liveVersion", { version: "2" }));

  // While the restore runs the dialog cannot be dismissed: Escape does nothing until the answer comes, and then it
  // is closed and says what was done. A slow answer is made by holding the request.
  await page.route(publishUrl, async (route) => {
    if (route.request().method() === "POST") await new Promise((done) => setTimeout(done, 1500));
    await route.continue();
  });
  await restore.click();
  await dialog
    .getByRole("button", { name: he("Publish.history.confirm", { version: "1" }) })
    .click();
  await expect(dialog.getByRole("button", { name: he("Publish.history.cancel") })).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeVisible();
  await expect(dialog).toBeHidden();
  await page.unroute(publishUrl);
  await expect(history.getByRole("status")).toHaveText(
    he("Publish.history.restored", { version: "1" }),
  );
  // And nothing still says version 2 is the one that answers (T345).
  await expect(result.filter({ hasText: he("Publish.result.done", { version: "2" }) })).toHaveCount(
    0,
  );

  // Version 1 is live again, nothing was copied, and the next version is 3: the draft is what it was (version 2's).
  await expect(main).toContainText(he("Publish.liveVersion", { version: "1" }));
  await expect(history.locator('tr[data-version="2"]')).toContainText(
    he("Publish.history.replaced"),
  );
  await expect(submit(3)).toBeDisabled();
  await expect(page.locator('section[aria-labelledby="publish-changes"]')).toBeVisible();
  await page.reload();
  await expect(main).toContainText(he("Publish.liveVersion", { version: "1" }));

  // The English screen, left to right, at a desk's width and a phone's.
  await page.goto(`${webUrl}/en/businesses/${id}/publish`);
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(en("Publish.title"));
  await expect(page.getByRole("region", { name: en("Publish.gates.title") })).toBeVisible();
  await shot(page, "publish-en-1280");
  await page.setViewportSize({ width: 390, height: 900 });
  await noSidewaysScroll(page, "the English screen at 390");
  await page.setViewportSize({ width: 1280, height: 900 });
});

test("publish: a conflict about a critical fact blocks, a fact said to be none is listed apart", async ({
  page,
}) => {
  const id = await newBusiness(page, "publishconflict");
  const api = `/v1/businesses/${id}`;
  await callApi(page, "POST", `${api}/brain/services`, {
    name: "תספורת אישה",
    price_kind: "fixed",
    price_amount: 120,
    duration_minutes: 45,
  });
  await completeCriticalFacts(page, id);
  // No phone, and the owner said there is none: it passes, and is listed apart.
  runBusinessSql(
    `update public.business_locations set phone = null where business_id = '${id}'; ` +
      "insert into public.brain_nones (business_id, kind, field, quote) " +
      `values ('${id}', 'location', 'phone', 'אין טלפון')`,
  );
  // A price on a website that is not the one known: a conflict about a critical fact.
  await suggestFacts(page, id, [
    {
      kind: "service",
      source: "website",
      source_name: "salon.example",
      source_place: "https://salon.example/prices",
      fields: { name: "תספורת אישה", price_kind: "fixed", price_amount: "150.00" },
      quote: "תספורת אישה – 150 ₪",
    },
    {
      kind: "service",
      source: "website",
      source_name: "salon.example",
      source_place: "https://salon.example/about",
      fields: { name: "תספורת אישה", description: "כולל חפיפה" },
      quote: "תספורת אישה כולל חפיפה",
    },
  ]);

  await page.goto(`/businesses/${id}/publish`);
  const gate = (name: string) => page.locator(`[data-gate="${name}"]`);
  await expect(gate("critical_conflicts")).toHaveAttribute("data-passed", "false");
  await expect(gate("critical_conflicts")).toContainText(he("Catalog.services.prices.label"));
  await expect(
    gate("critical_conflicts").getByRole("link", {
      name: he("Publish.gates.critical_conflicts.toSuggestions"),
    }),
  ).toHaveAttribute("href", `/businesses/${id}/details`);
  await expect(gate("critical_facts")).toHaveAttribute("data-passed", "true");
  await expect(gate("critical_facts")).toContainText(he("Publish.gates.apartTitle"));
  await expect(gate("critical_facts")).toContainText(he("Catalog.location.phone.label"));
  await expect(page.getByRole("checkbox")).toBeDisabled();
  await expect(
    page.getByRole("button", { name: he("Publish.action.submit", { version: "1" }) }),
  ).toBeDisabled();
  // The suggestion about the description alone is not a conflict about a critical fact: one item, the price.
  await expect(gate("critical_conflicts").getByRole("listitem")).toHaveCount(1);
});
