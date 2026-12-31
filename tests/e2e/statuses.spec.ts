import { Buffer } from "node:buffer";
import { randomUUID } from "node:crypto";
import { expect, test, type Page, type PlaywrightWorkerArgs } from "@playwright/test";
import { businessCountOf, emailOf, runTag } from "./support/admin-sql";
import { chooseCategory, signUp } from "./support/auth";
import { postFromForeignOrigin } from "./support/foreign-origin";
import { en, he } from "./support/messages";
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

// T228. The home page reads the session: a signed-in owner is sent to their businesses, and a person the
// web cannot verify gets the welcome page.
const HOMES = [
  ["/", "/businesses", "/sign-up", he],
  ["/en", "/en/businesses", "/en/sign-up", en],
] as const;

type Cookie = { name: string; value: string };

// One GET with exactly these cookies, from a context with none of its own.
async function getWith(
  playwright: PlaywrightWorkerArgs["playwright"],
  path: string,
  sent: Cookie[],
) {
  const context = await playwright.request.newContext();
  try {
    const response = await context.get(`${webUrl}${path}`, {
      maxRedirects: 0,
      headers: { cookie: sent.map(({ name, value }) => `${name}=${value}`).join("; ") },
    });
    return {
      status: response.status(),
      location: response.headers()["location"],
      cookiesSet: response
        .headersArray()
        .filter((h) => h.name.toLowerCase() === "set-cookie")
        .map((h) => h.value),
      body: await response.text(),
    };
  } finally {
    await context.dispose();
  }
}

// The real session as it would be an hour after it ran out: the same cookie names and the same number of
// chunks (`support/api.ts` shows the format). By default its refresh token is one Auth does not know;
// "kept" leaves the real one. Never printed.
function expired(real: Cookie[], refresh: "unknown" | "kept" = "unknown"): Cookie[] {
  const value = real.map((cookie) => cookie.value).join("");
  const session = JSON.parse(
    Buffer.from(value.slice("base64-".length), "base64url").toString("utf8"),
  ) as object;
  const ended = {
    ...session,
    expires_at: Math.floor(Date.now() / 1000) - 3600,
    ...(refresh === "unknown" && { refresh_token: randomUUID() }),
  };
  const next = `base64-${Buffer.from(JSON.stringify(ended)).toString("base64url")}`;
  const size = Math.ceil(next.length / real.length);
  return real.map(({ name }, i) => ({ name, value: next.slice(i * size, (i + 1) * size) }));
}

test("statuses: `/` sends a signed-in owner to their businesses, and a bad, ended or signed-out session gets the welcome page", async ({
  page,
  playwright,
}) => {
  await page.goto("/sign-up");
  await signUp(page, emailOf("statushome"));
  await expect(page).toHaveURL(`${webUrl}/businesses`);

  for (const [path, list] of HOMES) {
    const response = await page.request.get(`${webUrl}${path}`, { maxRedirects: 0 });
    expect(response.status(), path).toBe(307);
    expect(response.headers()["location"], path).toBe(list);
    expect(response.headers()["cache-control"], path).toMatch(/no-store/);
  }

  // The sign-in page keeps showing its form to a signed-in person, so a session the web accepts and the
  // API refuses ends there and does not loop.
  const signIn = await page.goto("/sign-in");
  expect(signIn?.status()).toBe(200);
  expect(new URL(page.url()).pathname).toBe("/sign-in");
  await expect(page.getByLabel(he("SignIn.email"))).toBeVisible();

  const real = (await page.context().cookies())
    .filter((cookie) => /^sb-.+-auth-token(\.\d+)?$/.test(cookie.name))
    .sort((a, b) => a.name.localeCompare(b.name, "en", { numeric: true }))
    .map(({ name, value }) => ({ name, value }));
  expect(real.length, "session cookies").toBeGreaterThan(0);

  // The control: sent this way, the real cookies are read.
  expect((await getWith(playwright, "/", real)).status).toBe(307);

  const garbage = real.map(({ name }) => ({ name, value: "garbage" }));
  for (const [kind, sent] of [
    ["a garbage cookie", garbage],
    ["an expired session", expired(real)],
  ] as const) {
    for (const [path, , signUpPath, message] of HOMES) {
      const answer = await getWith(playwright, path, sent);
      expect(answer.status, `${path} with ${kind}`).toBe(200);
      expect(answer.location, `${path} with ${kind}`).toBeUndefined();
      expect(answer.body).toMatch(new RegExp(`<h1 [^>]*>${message("Home.title")}</h1>`));
      expect(answer.body).toMatch(new RegExp(`<a [^>]*href="${signUpPath}"`));
      // Auth was asked and refused the refresh token: the session cookie is removed.
      if (kind === "an expired session") {
        expect(
          answer.cookiesSet.some(
            (set) => set.startsWith(`${real[0]!.name}=;`) && /max-age=0/i.test(set),
          ),
          `${path} removes the ended session`,
        ).toBe(true);
      }
    }
  }

  // An owner who comes back later: the access token has run out and the refresh token is good. The redirect
  // carries the new session. Last but the sign-out, because it uses the refresh token up.
  const back = await getWith(playwright, "/", expired(real, "kept"));
  expect(back.status).toBe(307);
  expect(back.location).toBe("/businesses");
  expect(
    back.cookiesSet.some(
      (set) => set.startsWith(`${real[0]!.name}=base64-`) && !/max-age=0/i.test(set),
    ),
    "the redirect carries the new session",
  ).toBe(true);

  // After sign-out, the same browser is a visitor.
  await page.goto("/businesses");
  await page.getByRole("button", { name: he("Account.signOut") }).click();
  await expect(page).toHaveURL(`${webUrl}/sign-in`);
  const home = await page.goto("/");
  expect(home?.status()).toBe(200);
  expect(page.url()).toBe(`${webUrl}/`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Home.title"));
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
