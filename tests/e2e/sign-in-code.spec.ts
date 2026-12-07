import { expect, test, type Page } from "@playwright/test";
import { emailOf, runAdminSql } from "./support/admin-sql";
import { randomPassword, signUp } from "./support/auth";
import { he } from "./support/messages";
import { countMessagesTo, signInCodeTo } from "./support/mailpit";
import { webUrl } from "./support/ports";

// T214 E1. Sign in with an emailed code, through Mailpit: an address with no account looks the same as
// one with an account (the code step, after at least 1.5 s) and gets no mail and no row; the real
// address gets one mail with the code, a wrong code is refused on the code step, and the right one,
// typed as "123 456", signs in and leaves exactly one session. The code is a credential: it is read
// from the mail and typed, never printed, and no assertion holds it. All text comes from the
// catalogues. Budget (Auth's shared per-IP limits): one sign-up, two code requests, two verifications.

const FLOOR_MS = 1500;

const codeField = (page: Page) => page.getByLabel(he("SignInCode.code"), { exact: true });
const sendButton = (page: Page) =>
  page.getByRole("button", { name: he("SignInCode.send"), exact: true });

// Asks for a code for `address` from the address step and waits for the code step. Returns how long
// the answer took.
async function askForCode(page: Page, address: string): Promise<number> {
  await page.getByLabel(he("SignIn.email")).fill(address);
  const started = Date.now();
  await sendButton(page).click();
  await expect(codeField(page)).toBeVisible();
  return Date.now() - started;
}

test("sign in by emailed code: the same answer for any address, one mail for the real one", async ({
  page,
}) => {
  const real = emailOf("codeuser");
  const ghost = emailOf("codeghost");

  // 1. An account, then signed out (the account page's own button).
  await page.goto("/sign-up");
  await signUp(page, real, randomPassword());
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  await page.goto("/account");
  await page.getByRole("button", { name: he("Account.signOut") }).click();
  await expect(page).toHaveURL(`${webUrl}/sign-in`);

  // 2. The code way, and an address with no account: the code step all the same, no sooner than the
  // floor, no mail and no account made.
  await page.getByRole("button", { name: he("SignInCode.wayCode") }).click();
  await expect(page.getByRole("button", { name: he("SignInCode.wayCode") })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  const ghostTook = await askForCode(page, ghost);
  expect(ghostTook, "an unknown address answers after the floor").toBeGreaterThanOrEqual(
    FLOOR_MS - 200,
  );
  await expect(page.locator("main bdi")).toHaveText(ghost);
  expect(await countMessagesTo(ghost), "mail to an address with no account").toBe(0);
  expect(
    runAdminSql(`select count(*) from auth.users where email = '${ghost}'`),
    "accounts made for an address with no account",
  ).toEqual(["0"]);

  // 3. Another address: the real one. One mail, the code, the same step.
  await page.getByRole("button", { name: he("SignInCode.otherAddress") }).click();
  await expect(page.getByLabel(he("SignIn.email"))).toBeFocused();
  const realTook = await askForCode(page, real);
  expect(realTook, "a known address answers after the floor").toBeGreaterThanOrEqual(
    FLOOR_MS - 200,
  );
  const emailShown = page.locator("main bdi");
  await expect(emailShown).toHaveText(real);
  await expect(emailShown).toHaveAttribute("dir", "ltr");
  await expect(codeField(page)).toBeFocused();
  await expect(page.getByRole("button", { name: he("SignInCode.resend") })).toBeDisabled();
  const code = await signInCodeTo(real);

  // 4. A wrong code: one message, focus back on the field, still on the code step, nobody signed in.
  const wrong = code === "000000" ? "111111" : "000000";
  await codeField(page).fill(wrong);
  await page.getByRole("button", { name: he("SignInCode.verify"), exact: true }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: he("CodeErrors.codeWrong") }),
  ).toBeVisible();
  await expect(codeField(page)).toBeFocused();
  await expect(page).toHaveURL(`${webUrl}/sign-in`);

  // 5. The right code, typed with a space as it is read in the mail, signs in and lands on the
  // businesses page, which loads through the API with that session.
  await codeField(page).fill(`${code.slice(0, 3)} ${code.slice(3)}`);
  await page.getByRole("button", { name: he("SignInCode.verify"), exact: true }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Businesses.title"));
  await expect(page.getByText(he("Businesses.loadError"))).toHaveCount(0);

  // What the browser kept: one session (one unsplit cookie, or chunks `.0`, `.1`, ... in a row, never
  // both), HttpOnly, SameSite=Lax, Path=/, and no verifier cookie of this flow. Booleans only.
  const kept = await page.context().cookies();
  const sessionCookies = kept.filter((c) => /^sb-.+-auth-token(\.\d+)?$/.test(c.name));
  const chunks = sessionCookies
    .map((c) => /\.(\d+)$/.exec(c.name)?.[1])
    .filter((n): n is string => n !== undefined)
    .map(Number)
    .sort((a, b) => a - b);
  const unsplit = sessionCookies.length - chunks.length;
  expect(
    (unsplit === 1 && chunks.length === 0) ||
      (unsplit === 0 && chunks.length > 0 && chunks.every((n, i) => n === i)),
    "the session cookies are one session, not two",
  ).toBe(true);
  expect(
    sessionCookies.every((c) => c.httpOnly && c.sameSite === "Lax" && c.path === "/"),
    "the session cookies are HttpOnly, SameSite=Lax, Path=/",
  ).toBe(true);
  expect(
    kept.some((c) => /-code-verifier$/.test(c.name)),
    "a code-verifier cookie is left in the browser",
  ).toBe(false);
});
