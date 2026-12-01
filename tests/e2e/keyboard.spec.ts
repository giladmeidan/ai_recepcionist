import { expect, test, type Page } from "@playwright/test";
import { runTag } from "./support/admin-sql";
import { he } from "./support/messages";

// Presses Tab (real key events) until the link to the other language has focus; at most 5 presses.
async function tabToSwitch(page: Page, hreflang: string) {
  const link = page.locator(`a[hreflang="${hreflang}"]`);
  for (let presses = 0; presses < 5; presses += 1) {
    await page.keyboard.press("Tab");
    if (await link.evaluate((el) => el === document.activeElement)) return link;
  }
  throw new Error(`Tab did not reach the link with hreflang=${hreflang} in 5 presses`);
}

// T015 UX note 1. A mouse click on the switch is not keyboard focus (browser policy), so it is not
// asserted here.
for (const [path, other] of [
  ["/", "en"],
  ["/en?x=1", "he"],
] as const) {
  test(`keyboard: the language switch shows a focus ring on Tab (${path})`, async ({ page }) => {
    await page.goto(path);
    const link = await tabToSwitch(page, other);
    await expect(link).toBeFocused();
    // The switch keeps the query (T015): after hydration the link is to the same page, same query.
    if (path.includes("?")) await expect(link).toHaveAttribute("href", /\?x=1$/);
    expect(await link.evaluate((el) => el.matches(":focus-visible"))).toBe(true);
    const ring = await link.evaluate((el) => {
      const style = getComputedStyle(el);
      // The colour of the --ring token, resolved in the page by the browser.
      const probe = document.createElement("span");
      probe.style.color = "var(--ring)";
      document.body.append(probe);
      const token = getComputedStyle(probe).color;
      probe.remove();
      return {
        style: style.outlineStyle,
        width: style.outlineWidth,
        offset: style.outlineOffset,
        color: style.outlineColor,
        token,
      };
    });
    expect(ring).toMatchObject({ style: "solid", width: "2px", offset: "2px" });
    expect(ring.color).toBe(ring.token);
  });
}

// T018 UX nit 2, Decision 8 of tasks/T013-e2e-harness.md. On the Hebrew 404 the DOM order is the
// header (the language switch, at the header's end: the left in RTL) and then the page (Home, at
// the start: the right). Tab follows that order, the reading order of an RTL page, so the switch
// comes first although it is visually on the left. That is judged acceptable (WCAG 2.4.3, meaning
// preserved), and this test records it: the switch comes before Home. It does not say the switch
// is the first focusable thing on the page, so a skip link added later would not break it. A change
// of the order itself is an apps/web task, not a reason to loosen this test.
test("keyboard: Tab order on the Hebrew 404 is the language switch, then Home", async ({
  page,
}) => {
  const response = await page.goto(`/e2e-missing-${runTag()}`);
  expect(response?.status()).toBe(404);
  await expect(page.locator("html")).toHaveAttribute("lang", "he");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");

  const english = page.getByRole("link", { name: he("LocaleSwitch.names.en") });
  const home = page.getByRole("link", { name: he("NotFound.home") });
  const switchHasFocus = () => english.evaluate((el) => el === document.activeElement);
  for (let presses = 0; presses < 5 && !(await switchHasFocus()); presses += 1) {
    await page.keyboard.press("Tab");
  }
  await expect(english).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(home).toBeFocused();

  const [englishBox, homeBox] = [await english.boundingBox(), await home.boundingBox()];
  expect(englishBox).not.toBeNull();
  expect(homeBox).not.toBeNull();
  // The switch is visually to the left of Home.
  expect(englishBox!.x).toBeLessThan(homeBox!.x);
});
