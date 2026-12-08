import { expect, test, type Page } from "@playwright/test";
import { emailOf, runAdminSql } from "./support/admin-sql";
import { randomPassword, signUp } from "./support/auth";
import { he } from "./support/messages";
import { countMessagesTo, signInCodeTo } from "./support/mailpit";
import { webUrl } from "./support/ports";

// T214 E1. Sign in with an emailed code, through Mailpit: an address with no account looks the same as
// one with an account (the code step, after at least 1.5 s) and gets no mail and no row; the real
// address gets one mail with the code, a wrong code is refused on the code step, "send again" (after
// the browser's clock is moved on 61 s) restarts the countdown and clears that refusal, and the right
// code, typed as "123 456", signs in and lands on the page the link asked for (`next`), leaving
// exactly one session. The code is a credential: it is read from the mail and typed, never printed,
// and no assertion holds it. All text comes from the catalogues. Budget (Auth's shared per-IP
// limits): one sign-up, three code requests (the third is answered by Auth's one-mail-a-minute
// limit, so it sends no mail and the first code stays valid), two verifications.

const FLOOR_MS = 1500;

const codeField = (page: Page) => page.getByLabel(he("SignInCode.code"), { exact: true });
const sendButton = (page: Page) =>
  page.getByRole("button", { name: he("SignInCode.send"), exact: true });

// Types the code. Playwright's own error for a failed `fill` prints the value, so the failure is
// caught and rethrown without it (as the recovery spec does for its link).
async function typeCode(page: Page, value: string): Promise<void> {
  try {
    await codeField(page).fill(value);
  } catch {
    throw new Error("typing the code failed (the code is not printed)");
  }
}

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

  // 2. The sign-in page the way a link to a page behind sign-in leads to it, with the browser's
  // clock under test control (time still flows; it can be moved on). The code way, and an address with no account: the code step all the same, no sooner than the
  // floor, no mail and no account made.
  await page.clock.install();
  await page.goto("/sign-in?next=%2Faccount");
  await page.getByRole("radio", { name: he("SignInCode.wayCode") }).click();
  await expect(page.getByRole("radio", { name: he("SignInCode.wayCode") })).toBeChecked();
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
  await expect(page.getByLabel(he("SignIn.email"))).toHaveValue(ghost);
  const realTook = await askForCode(page, real);
  expect(realTook, "a known address answers after the floor").toBeGreaterThanOrEqual(
    FLOOR_MS - 200,
  );
  const emailShown = page.locator("main bdi");
  await expect(emailShown).toHaveText(real);
  await expect(emailShown).toHaveAttribute("dir", "ltr");
  await expect(codeField(page)).toBeFocused();
  const resend = page.getByRole("button", { name: he("SignInCode.resend") });
  await expect(resend).toBeDisabled();
  await expect(
    resend,
    "the disabled button is described by the countdown",
  ).toHaveAccessibleDescription(/\d/);
  const code = await signInCodeTo(real);

  // 4. A wrong code: one message, focus back on the field, still on the code step, nobody signed in.
  const wrong = code === "000000" ? "111111" : "000000";
  await typeCode(page, wrong);
  await page.getByRole("button", { name: he("SignInCode.verify"), exact: true }).click();
  const refusal = page.getByRole("alert").filter({ hasText: he("CodeErrors.codeWrong") });
  await expect(refusal).toBeVisible();
  await expect(codeField(page)).toBeFocused();
  await expect(codeField(page)).toHaveAttribute("aria-invalid", "true");
  await expect(page).toHaveURL(`${webUrl}/sign-in?next=%2Faccount`);

  // 5. Send again: after 61 s of the browser's clock the button is on; Auth answers inside its own
  // minute, so no mail comes (Auth's limit is the same answer as a sent code, by design); the page
  // shows the new-code line, the old refusal is gone, and the countdown starts again.
  await page.clock.fastForward(61_000);
  await expect(resend).toBeEnabled();
  await expect(resend).not.toHaveAccessibleDescription(/\d/);
  await resend.click();
  await expect(page.getByRole("status").filter({ hasText: he("SignInCode.resent") })).toBeVisible();
  await expect(refusal).toHaveCount(0);
  await expect(codeField(page)).not.toHaveAttribute("aria-invalid", "true");
  await expect(resend).toBeDisabled();
  await expect(resend).toHaveAccessibleDescription(/\d/);
  await expect(codeField(page)).toBeFocused();
  expect(await countMessagesTo(real), "mail after send again inside Auth's minute").toBe(1);

  // 6. The right code, typed with a space as it is read in the mail, signs in and lands on the page
  // `next` asked for, which loads through the API with that session.
  await typeCode(page, `${code.slice(0, 3)} ${code.slice(3)}`);
  await page.getByRole("button", { name: he("SignInCode.verify"), exact: true }).click();
  await expect(page).toHaveURL(`${webUrl}/account`);
  await expect(page.getByText(real, { exact: true }).first()).toBeVisible();
  await expect(page.getByText(he("Account.loadError"))).toHaveCount(0);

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

// No account and no request to Auth: the sign-in page's way toggle keeps the typed address both ways,
// and "show password" flips the field between hidden and plain text and back. T217: the ways are a
// radio group (the kit's segmented control), chosen by a click and by the arrow keys; the password
// field is found inside the form, since the "password" way's radio has the same name.
test("sign in page: the way toggle keeps the address, show password flips the field", async ({
  page,
}) => {
  await page.goto("/sign-in");
  const address = "toggle-check@example.com";
  const email = page.getByLabel(he("SignIn.email"));
  await email.fill(address);

  const password = page.locator("form").getByLabel(he("SignIn.password"), { exact: true });
  await expect(password).toHaveAttribute("type", "password");
  await page.getByRole("button", { name: he("AuthLook.showPassword") }).click();
  await expect(password).toHaveAttribute("type", "text");
  await page.getByRole("button", { name: he("AuthLook.hidePassword") }).click();
  await expect(password).toHaveAttribute("type", "password");

  const ways = page.getByRole("radiogroup", { name: he("SignInCode.waysLabel") });
  const byPassword = ways.getByRole("radio", { name: he("SignInCode.wayPassword") });
  const byCode = ways.getByRole("radio", { name: he("SignInCode.wayCode") });
  await expect(byPassword).toBeChecked();
  await byCode.click();
  await expect(byCode).toBeChecked();
  await expect(page.getByLabel(he("SignIn.email"))).toHaveValue(address);
  await byPassword.click();
  await expect(byPassword).toBeChecked();
  await expect(page.getByLabel(he("SignIn.email"))).toHaveValue(address);

  // By keyboard: the group is one Tab stop and an arrow key moves the choice (and the form) along
  // (down and up, which mean next and previous whatever the direction of the page).
  await byPassword.focus();
  await page.keyboard.press("ArrowDown");
  await expect(byCode).toBeChecked();
  await expect(byCode).toBeFocused();
  await expect(page.getByLabel(he("SignInCode.code"), { exact: true })).toHaveCount(0);
  await expect(sendButton(page)).toBeVisible();
  await expect(page.getByLabel(he("SignIn.email"))).toHaveValue(address);
  await page.keyboard.press("ArrowUp");
  await expect(byPassword).toBeChecked();
  await expect(password).toBeVisible();
});
