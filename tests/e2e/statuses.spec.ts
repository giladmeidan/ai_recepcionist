import { randomUUID } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { businessCountOf, emailOf, runTag } from "./support/admin-sql";
import { chooseCategory, signUp } from "./support/auth";
import { postFromForeignOrigin } from "./support/foreign-origin";
import { he } from "./support/messages";
import { webUrl } from "./support/ports";

// T093 (in T102). The HTTP statuses and redirects the unit tests can only imitate: a layout that calls
// `notFound()` or `redirect()` answers a real 404 or 307 only while nothing above it has started the
// response, and only a production build and a real request show that.

const SIGNED_OUT = [
  ["/businesses", "/sign-in?next=%2Fbusinesses"],
  ["/businesses/new", "/sign-in?next=%2Fbusinesses%2Fnew"],
  ["/account", "/sign-in?next=%2Faccount"],
  ["/en/account", "/en/sign-in?next=%2Faccount"],
  // Not a signed-in page: without a fresh recovery session it sends the person to ask for a link.
  ["/reset-password", "/forgot-password?error=link"],
] as const;

for (const [path, target] of SIGNED_OUT) {
  test(`statuses: ${path} signed out is a real 307 to ${target}`, async ({ request }) => {
    const response = await request.get(`${webUrl}${path}`, { maxRedirects: 0 });
    expect(response.status()).toBe(307);
    expect(response.headers()["location"]).toBe(target);
  });
}

test("statuses: a business page signed out is a 307 to sign-in, and a malformed id a 404", async ({
  request,
}) => {
  const id = randomUUID();
  // The layout decides for every page under it, and it knows the business but not the page: `next` is the
  // overview.
  for (const path of ["", "/details", "/details/contact", "/details/services/new"]) {
    const asked = await request.get(`${webUrl}/businesses/${id}${path}`, { maxRedirects: 0 });
    expect(asked.status(), path).toBe(307);
    expect(asked.headers()["location"]).toBe(`/sign-in?next=%2Fbusinesses%2F${id}`);
  }
  const malformed = await request.get(`${webUrl}/businesses/not-a-uuid`, { maxRedirects: 0 });
  expect(malformed.status()).toBe(404);
});

async function expectNotFound(page: Page, path: string) {
  const response = await page.goto(path);
  expect(response?.status(), path).toBe(404);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("NotFound.title"));
}

async function fillCreateForm(page: Page, name: string) {
  await page.goto("/businesses/new");
  await page.getByLabel(he("CreateBusiness.nameLabel")).fill(name);
  await chooseCategory(page, "hair_salon");
}

// One test, so it needs two sign-ups and not four: the create form posted from another site, its
// double click, and then what a second user is told about the business it made.
test("statuses: create refuses a foreign Origin, a double click makes one business, and nobody else finds it", async ({
  page,
  browser,
}) => {
  const email = emailOf("statusowner");
  const submit = page.getByRole("button", { name: he("CreateBusiness.submit") });
  await page.goto("/sign-up");
  await signUp(page, email);
  await expect(page).toHaveURL(`${webUrl}/businesses`);

  // The real form and the real session, with only the `Origin` of the post changed. Next compares it with
  // the host and runs nothing.
  await fillCreateForm(page, `Foreign ${runTag()}`);
  const target = `${webUrl}/businesses/new`;
  const refused = await postFromForeignOrigin(page, target);
  await submit.click();
  await expect.poll(() => refused).toEqual([500]);
  expect(businessCountOf(email)).toBe(0);
  await page.unroute(target);

  // The same post with the browser's own `Origin` is taken, so the refusal above was the header's. A
  // double click sends it once.
  await fillCreateForm(page, `Double ${runTag()}`);
  let posts = 0;
  page.on("request", (r) => (posts += r.url() === target && r.method() === "POST" ? 1 : 0));
  await submit.dblclick();
  // A new business lands on its setup agent (T203).
  await expect(page).toHaveURL(/\/businesses\/[0-9a-f-]{36}\/setup$/);
  await page.waitForLoadState("networkidle");
  expect(posts, "posts of the create form").toBe(1);
  expect(businessCountOf(email), "one business and its one membership").toBe(2);
  const own = new URL(page.url()).pathname.replace(/\/setup$/, "");
  expect((await page.reload())?.status()).toBe(200);

  // A second user, in a browser of their own. Another user's business, an id that does not exist and
  // a malformed one are the same page.
  const context = await browser.newContext({ baseURL: webUrl });
  const other = await context.newPage();
  await other.goto("/sign-up");
  await signUp(other, emailOf("statusother"));
  await expect(other).toHaveURL(`${webUrl}/businesses`);
  for (const path of [own, `/businesses/${randomUUID()}`, "/businesses/not-a-uuid"]) {
    await expectNotFound(other, path);
    await expectNotFound(other, `${path}/details`);
    await expectNotFound(other, `${path}/setup`);
    await expectNotFound(other, `${path}/details/contact`);
    await expectNotFound(other, `${path}/details/services/new`);
  }
  await context.close();
});
