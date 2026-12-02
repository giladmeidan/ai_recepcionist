import { expect, test, type Page } from "@playwright/test";
import { emailOf } from "./support/admin-sql";
import { randomPassword, signIn, signUp } from "./support/auth";
import { he } from "./support/messages";
import { recoveryLinkTo } from "./support/mailpit";
import { webUrl } from "./support/ports";

// The page's current URL without its query and fragment: a failing assertion must never print the
// emailed link's code, which sits in the query while the callback runs. (When Auth refuses a used
// link it puts its `error=...` details in a fragment too; the callback's `Location` ends in an empty
// fragment, so the browser does not carry them over. It shows the bare `#` until Next's router starts
// and rewrites the URL, so the step that opens the used link waits for that.)
const currentPath = (page: Page) => () => {
  const url = new URL(page.url());
  return `${url.origin}${url.pathname}`;
};
const currentPathAndQuery = (page: Page) => () => {
  const url = new URL(page.url());
  return `${url.origin}${url.pathname}${url.search}`;
};

// Opens the link as a person does: in this browser. Playwright's own error for a failed navigation
// prints the URL, which holds a one-time token, so the failure is caught and rethrown without it.
async function openLink(page: Page, link: string): Promise<void> {
  try {
    await page.goto(link);
  } catch {
    throw new Error("opening the recovery link failed (the link is not printed: it holds a token)");
  }
}

// Signs out with the button in the header of the account page (T075: the page's body has none).
async function signOut(page: Page): Promise<void> {
  await page.goto("/account");
  await page.getByRole("button", { name: he("Account.signOut") }).click();
  await expect(page).toHaveURL(`${webUrl}/sign-in`);
}

// T092 E1. The whole password-recovery loop in one browser, through Mailpit: ask, open the emailed
// link, choose a new password, stay signed in, sign in with the new password and not the old one, and
// find the link used up. All text comes from the catalogues.
test("recovery: forgot the password, use the emailed link, choose a new one", async ({ page }) => {
  const email = emailOf("recovery");
  const oldPassword = randomPassword();
  const newPassword = randomPassword();

  // 1. An account, then signed out with the account page's own button.
  await page.goto("/sign-up");
  await signUp(page, email, oldPassword);
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  await signOut(page);

  // 2. The way in from sign-in, then the request.
  await page.getByRole("link", { name: he("SignIn.forgotPassword") }).click();
  await expect(page).toHaveURL(`${webUrl}/forgot-password`);
  await page.getByLabel(he("SignIn.email")).fill(email);
  await page.getByRole("button", { name: he("ForgotPassword.submit") }).click();
  await expect(page.getByRole("status").filter({ hasText: email })).toContainText(
    he("ForgotPassword.sent", { email }),
  );

  // 3. The emailed link, opened in this same browser (the verifier cookie is here). It must point at
  // Auth on this machine and return to this run's web server, or it is not opened at all.
  const link = await recoveryLinkTo(email);
  const target = new URL(link);
  expect(target.hostname).toBe("127.0.0.1");
  const returnTo = new URL(target.searchParams.get("redirect_to") ?? "");
  expect(`${returnTo.origin}${returnTo.pathname}`).toBe(`${webUrl}/auth/recovery`);
  await openLink(page, link);
  await expect.poll(currentPath(page)).toBe(`${webUrl}/reset-password`);

  // What the browser kept: one session (one unsplit cookie, or only chunks `.0`, `.1`, ... in a row,
  // never both), HttpOnly, SameSite=Lax, Path=/, and no verifier cookie left. Only booleans are
  // asserted, so a failure cannot print a cookie value.
  const kept = await page.context().cookies();
  const sessionCookies = kept.filter((c) => /^sb-.+-auth-token(\.\d+)?$/.test(c.name));
  const chunks = sessionCookies
    .map((c) => /\.(\d+)$/.exec(c.name)?.[1])
    .filter((n): n is string => n !== undefined)
    .map(Number)
    .sort((a, b) => a - b);
  const unsplit = sessionCookies.length - chunks.length;
  const oneSession =
    (unsplit === 1 && chunks.length === 0) ||
    (unsplit === 0 && chunks.length > 0 && chunks.every((n, i) => n === i));
  expect(oneSession, "the session cookies are one session, not two").toBe(true);
  expect(
    sessionCookies.every((c) => c.httpOnly && c.sameSite === "Lax" && c.path === "/"),
    "the session cookies are HttpOnly, SameSite=Lax, Path=/",
  ).toBe(true);
  expect(
    kept.some((c) => /-code-verifier$/.test(c.name)),
    "a code-verifier cookie is left in the browser",
  ).toBe(false);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("ResetPassword.title"));
  const account = page.locator("main bdi");
  await expect(account).toHaveText(email);
  await expect(account).toHaveAttribute("dir", "ltr");

  // 4. A new password, the confirmation, and on to the businesses (still signed in).
  await page.getByLabel(he("ResetPassword.newPassword")).fill(newPassword);
  await page.getByRole("button", { name: he("ResetPassword.submit") }).click();
  await expect(
    page.getByRole("status").filter({ hasText: he("ResetPassword.done") }),
  ).toBeVisible();
  await expect(page.getByLabel(he("ResetPassword.newPassword"))).toHaveCount(0);
  await page.getByRole("link", { name: he("ResetPassword.continue") }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses`);

  // 5. Signed out: the old password is refused, the new one works.
  await signOut(page);
  await signIn(page, email, oldPassword);
  await expect(
    page.getByRole("alert").filter({ hasText: he("AuthErrors.invalidCredentials") }),
  ).toBeVisible();
  await expect(page).toHaveURL(`${webUrl}/sign-in`);
  await signIn(page, email, newPassword);
  await expect(page).toHaveURL(`${webUrl}/businesses`);

  // 6. The link is used up: it leads back to the request page, says so, and leaves the signed-in
  // session alone.
  await openLink(page, link);
  await expect.poll(currentPathAndQuery(page)).toBe(`${webUrl}/forgot-password?error=link`);
  // Nothing of Auth's refusal (or of a token) is left in the address bar. Booleans only, so a failure
  // cannot print the URL. The wait is for the bare `#` of the callback's `Location`, which goes when the
  // router starts; a fragment with something in it stays, and fails here.
  await expect
    .poll(() => page.url().includes("#"), { message: "the address bar has a fragment" })
    .toBe(false);
  const address = page.url();
  expect(address.includes("error_description"), "error_description is in the address bar").toBe(
    false,
  );
  expect(address.includes("access_token"), "access_token is in the address bar").toBe(false);
  await expect(page.getByText(he("ForgotPassword.linkInvalid"))).toBeVisible();
  await page.goto("/businesses");
  await expect(page).toHaveURL(`${webUrl}/businesses`);
});
