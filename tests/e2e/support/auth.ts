import { randomBytes } from "node:crypto";
import { expect, type Page } from "@playwright/test";
import { he } from "./messages";

// A password of at least 8 characters, different every run. Test data, not copy.
export function randomPassword(): string {
  return `Pw-${randomBytes(12).toString("hex")}`;
}

// Fills the sign-up form the way a person does and submits it. Local Auth has email confirmations
// off, so a session exists at once and the action redirects on.
export async function signUp(page: Page, email: string): Promise<void> {
  await page.getByLabel(he("SignIn.email")).fill(email);
  await page.getByLabel(he("SignIn.password")).fill(randomPassword());
  await page.getByRole("button", { name: he("SignUp.submit") }).click();
}

export async function expectHebrewRtl(page: Page): Promise<void> {
  const html = page.locator("html");
  await expect(html).toHaveAttribute("lang", "he");
  await expect(html).toHaveAttribute("dir", "rtl");
}

// Picks a category the way a person does: by clicking its toggle. The radio itself is visually
// hidden (`sr-only`), so Playwright's `check()` would wait for a hit target that is not there.
export async function chooseCategory(page: Page, code: string): Promise<void> {
  await page.getByText(he(`Categories.${code}`), { exact: true }).click();
  await expect(page.getByRole("radio", { name: he(`Categories.${code}`) })).toBeChecked();
}
