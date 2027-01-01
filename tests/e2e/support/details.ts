import { expect, type Page } from "@playwright/test";
import { emailOf, runTag } from "./admin-sql";
import { callApi } from "./api";
import { signUp } from "./auth";
import { he } from "./messages";
import { webUrl } from "./ports";

// Signs up a new owner and makes their business through the API (the create form has its own tests).
export async function newBusiness(page: Page, user: string, password?: string): Promise<string> {
  await page.goto("/sign-up");
  await signUp(page, emailOf(user), password);
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  const { id } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: `מספרת פרטים ${runTag()}`,
    time_zone: "Asia/Jerusalem",
    category: "hair_salon",
  });
  return id;
}

export const form = (key: string) => he(`DetailsForm.${key}`);
export const field = (page: Page, key: string) => page.getByLabel(form(key), { exact: true });
export const saveButton = (page: Page) => page.getByRole("button", { name: form("save") });
