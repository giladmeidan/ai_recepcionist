import { expect, test } from "@playwright/test";
import { emailOf, runTag } from "./support/admin-sql";
import { callApi } from "./support/api";
import { signUp } from "./support/auth";
import { he } from "./support/messages";
import { webUrl } from "./support/ports";

// T102, the landing page of a business's details: what it says while nothing is filled in, why it then
// cannot be published, and the publish itself. The details are filled in through the API here.
test("details: publish is refused until there is something to publish, then makes one version per click", async ({
  page,
}) => {
  await page.goto("/sign-up");
  await signUp(page, emailOf("details"));
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  const { id } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: `מספרת פרטים ${runTag()}`,
    time_zone: "Asia/Jerusalem",
    category: "hair_salon",
  });
  const brain = `/v1/businesses/${id}/brain`;
  const details = `${webUrl}/businesses/${id}/details`;

  // From the sidebar, whose one current item follows the page.
  await page.goto(`/businesses/${id}`);
  const sidebar = page.getByRole("navigation", { name: he("Sidebar.navLabel") });
  const current = sidebar.locator("[aria-current]");
  await expect(current).toHaveText(he("Sidebar.overview"));
  await expect(sidebar).toContainText(he("Categories.hair_salon"));
  await sidebar.getByRole("link", { name: he("Sidebar.details") }).click();
  await expect(page).toHaveURL(details);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Details.title"));
  await expect(current).toHaveText(he("Sidebar.details"));

  const main = page.locator("main");
  const alert = main.getByRole("alert");
  const status = main.getByRole("status");
  const publish = main.getByRole("button", { name: he("Publish.submit") });
  await expect(main.getByText(he("Details.notFilled"), { exact: true })).toHaveCount(7);
  await expect(main).toContainText(he("Details.draftNever"));

  // Nothing to publish: both reasons, each with a link to its section. The button has the focus again.
  await publish.click();
  await expect(alert).toContainText(he("Publish.refused"));
  await expect(alert.getByRole("link")).toHaveCount(2);
  for (const [index, section] of ["services", "hours"].entries()) {
    await expect(alert.getByRole("link").nth(index)).toHaveAttribute(
      "href",
      `/businesses/${id}/details/${section}`,
    );
  }
  await expect(publish).toBeFocused();

  const service = { name: "תספורת", price_kind: "fixed", price_amount: "120" };
  const { id: serviceId } = await callApi<{ id: string }>(
    page,
    "POST",
    `${brain}/services`,
    service,
  );
  await callApi(page, "PUT", `${brain}/weekly-hours`, {
    days: [{ weekday: 0, opens_at: "09:00", closes_at: "18:00" }],
  });
  await callApi(page, "PUT", `${brain}/location`, { city: "גבעתיים" });
  await page.reload();
  await expect(main.getByText(he("Details.notFilled"), { exact: true })).toHaveCount(4);
  await expect(main).toContainText(he("Details.counts.weekdays", { count: "1" }));
  await expect(sidebar).toContainText("גבעתיים");
  await expect(sidebar).not.toContainText(he("Categories.hair_salon"));

  // A double click posts once, so the answer is "published" and not the second one's "nothing changed".
  let posts = 0;
  page.on("request", (r) => (posts += r.url() === details && r.method() === "POST" ? 1 : 0));
  await publish.dblclick();
  await expect(status).toHaveText(he("Publish.done", { version: "1" }));
  expect(posts, "posts of the publish form").toBe(1);
  // The page around the form is the new one, without a reload.
  await expect(main).toContainText(he("Details.draftLive", { version: "1" }));

  await publish.click();
  await expect(status).toHaveText(he("Publish.unchanged", { version: "1" }));

  // An edit makes the next version, and a reload shows the same.
  await callApi(page, "PUT", `${brain}/services/${serviceId}`, { ...service, price_amount: "140" });
  await publish.click();
  await expect(status).toHaveText(he("Publish.done", { version: "2" }));
  await page.reload();
  await expect(main).toContainText(he("Publish.liveVersion", { version: "2" }));
  await expect(main).toContainText(he("Details.draftLive", { version: "2" }));

  // A phone: closed sidebar, no sideways scroll.
  await page.setViewportSize({ width: 375, height: 812 });
  const overflow = () =>
    page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
  expect(await overflow()).toBe(0);
});
