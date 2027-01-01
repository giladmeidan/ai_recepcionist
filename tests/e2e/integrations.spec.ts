import { expect, test, type Locator, type Page } from "@playwright/test";
import {
  addMember,
  calendarNeedsReconnect,
  emailOf,
  runTag,
  whatsappNeedsReconnect,
} from "./support/admin-sql";
import { signUp } from "./support/auth";
import { newBusiness } from "./support/details";
import { msg, type Locale } from "./support/messages";
import { webUrl } from "./support/ports";
import { shot } from "./support/shots";

// T303 step 4, "חיבורים" in a real browser. The API runs the fake Google (`GOOGLE_CALENDAR_FAKE=1`, see
// playwright.config.ts): it answers the token, revoke and calendar calls in its own process. Google's consent page is
// the one thing no process plays, so this test plays it: it intercepts the browser's visit to
// `https://accounts.google.com/` and sends it back to the redirect URI with a fake code made from the address's
// `code_challenge` and `state` (`fake_google.py`, `callback_for`). Everything after that is the real callback, the real
// API and the real card. Screenshots go to `E2E_SHOTS` (`E2E_SHOTS=tasks/evidence/T303 make e2e E2E_ARGS='-g חיבורים'`).

test.setTimeout(180_000);

const EMAIL = "salon.test@example.com";
const c = (key: string, locale: Locale = "he", values?: Record<string, string>) =>
  msg(locale, `Integrations.calendar.${key}`, values);
const page_ = (id: string, locale: Locale = "he") =>
  `${locale === "en" ? "/en" : ""}/businesses/${id}/integrations`;

type Grant = "full" | "partial" | "norefresh" | "denied";

// Google's consent page, as the owner would answer it. Only the authorization endpoint is answered; nothing else of
// Google's is ever reached from the browser.
async function playGoogle(page: Page, grant: Grant): Promise<void> {
  await page.unroute("https://accounts.google.com/**");
  await page.route("https://accounts.google.com/**", async (route) => {
    const asked = new URL(route.request().url());
    expect(asked.origin + asked.pathname).toBe("https://accounts.google.com/o/oauth2/v2/auth");
    const redirect = new URL(asked.searchParams.get("redirect_uri")!);
    expect(redirect.href).toBe(`${webUrl}/auth/google-calendar`);
    const state = asked.searchParams.get("state")!;
    if (grant === "denied") {
      redirect.searchParams.set("error", "access_denied");
    } else {
      const code = `fakecode.${asked.searchParams.get("code_challenge")}`;
      redirect.searchParams.set("code", grant === "full" ? code : `${code}.${grant}`);
    }
    redirect.searchParams.set("state", state);
    await route.fulfill({ status: 302, headers: { location: redirect.href } });
  });
}

const card = (page: Page) => page.locator("[data-calendar-state]");

// Connects through the button, and lands back on the card with `notice`.
async function connect(page: Page, id: string, grant: Grant, button: string, notice: string) {
  await playGoogle(page, grant);
  const landed = page.waitForURL(`${webUrl}${page_(id)}?calendar=${notice}`);
  await card(page).getByRole("button", { name: button, exact: true }).click();
  await landed;
  await expect(card(page).locator(`[data-notice="${notice}"]`)).toBeVisible();
  // Once shown, the notice is taken out of the address (UX2): it holds where the owner landed and nothing else,
  // never Google's code or state.
  await expect(page).toHaveURL(`${webUrl}${page_(id)}`);
  expect(page.url()).not.toMatch(/code=|state=|fakecode|calendar=/);
}

// Presses Tab from where the focus is until a control named `name` has it (UX5: the card's buttons are reachable
// from the keyboard).
async function tabTo(page: Page, name: string) {
  for (let presses = 0; presses < 40; presses += 1) {
    await page.keyboard.press("Tab");
    const focused = await page.evaluate(() => document.activeElement?.textContent?.trim() ?? "");
    if (focused === name) return;
  }
  throw new Error(`Tab never reached "${name}"`);
}

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
}

// The page at both widths, with its pictures.
async function look(page: Page, name: string, locale: Locale = "he", widths = [1280, 390]) {
  for (const width of widths) {
    await page.setViewportSize({ width, height: 900 });
    await noSidewaysScroll(page);
    await shot(page, `integrations-${name}-${locale}-${width}`);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

const buttons = (scope: Locator) => scope.getByRole("button");

test("חיבורים: connect Google Calendar, a refusal, needs reconnect, the settings line, disconnect", async ({
  page,
}) => {
  const id = await newBusiness(page, "integrations");
  await page.goto(`/businesses/${id}`);

  // The sidebar entry, in the setup group, after the receptionist's settings.
  const entry = page
    .getByRole("navigation")
    .getByRole("link", { name: msg("he", "Sidebar.integrations"), exact: true });
  await entry.click();
  await page.waitForURL(`${webUrl}${page_(id)}`);
  await expect(entry).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(msg("he", "Integrations.title"));
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");

  // Not connected: one button, to Google.
  await expect(card(page)).toHaveAttribute("data-calendar-state", "not_connected");
  await expect(buttons(card(page))).toHaveText([c("connect")]);
  await look(page, "not-connected");

  // The owner cancels on Google's page: a notice in plain words, nothing connected.
  await connect(page, id, "denied", c("connect"), "cancelled");
  await expect(card(page)).toHaveAttribute("data-calendar-state", "not_connected");
  await expect(card(page)).toContainText(c("notices.cancelled.title"));
  // A reload does not say it again (UX2).
  await page.reload();
  await expect(card(page).locator("[data-notice]")).toHaveCount(0);
  await tabTo(page, c("connect"));

  // The owner unticks one of the two permissions: refused, and said so.
  await connect(page, id, "partial", c("connect"), "missing_scope");
  await expect(card(page)).toHaveAttribute("data-calendar-state", "not_connected");
  await expect(card(page)).toContainText(c("notices.missing_scope.text"));
  await look(page, "refused-missing-scope");

  // Both permissions: connected, with the account's address, the primary calendar, what she can and cannot do.
  await connect(page, id, "full", c("connect"), "connected");
  await expect(card(page)).toHaveAttribute("data-calendar-state", "connected");
  for (const text of [EMAIL, c("primary"), c("can.check_availability"), c("can.create_booking")]) {
    await expect(card(page)).toContainText(text);
  }
  await expect(card(page)).toContainText(c("cannot"));
  await expect(card(page)).toContainText(c("events"));
  await expect(buttons(card(page))).toHaveText([c("check"), c("disconnect")]);

  // The check asks Google (the fake) and says the connection is fine, and when.
  await card(page)
    .getByRole("button", { name: c("check"), exact: true })
    .click();
  await expect(card(page).locator('[data-result="checked"]')).toHaveText(c("result.checked.ok"));
  await expect(card(page).locator("[data-notice]")).toHaveCount(0);
  await expect(card(page).locator("[data-last-check]")).toContainText(c("checkResult.ok"));
  // The check's server action does not bring the notice back into the address, and a reload does not say it again.
  expect(page.url()).not.toContain("calendar=");
  await page.reload();
  await expect(card(page)).toHaveAttribute("data-calendar-state", "connected");
  await expect(card(page).locator("[data-notice]")).toHaveCount(0);
  expect(page.url()).toBe(`${webUrl}${page_(id)}`);
  await look(page, "connected");

  // In English as well.
  await page.goto(page_(id, "en"));
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(card(page)).toContainText(c("status.connected", "en"));
  await look(page, "connected", "en", [1280]);

  // Google refused the token (as a check that met `invalid_grant` leaves it): the card says to reconnect.
  calendarNeedsReconnect(id);
  await page.goto(page_(id));
  await expect(card(page)).toHaveAttribute("data-calendar-state", "needs_reconnect");
  await expect(card(page)).toContainText(c("stateText.needs_reconnect"));
  await expect(buttons(card(page))).toHaveText([c("reconnect"), c("disconnect")]);
  await look(page, "needs-reconnect");

  // The receptionist's settings say so too, with the way to "חיבורים".
  await page.goto(`/businesses/${id}/receptionist`);
  const line = page.locator('[data-calendar="needs_reconnect"]');
  await expect(line).toContainText(
    msg("he", "Receptionist.configuration.calendar.needs_reconnect.line"),
  );
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await line.scrollIntoViewIfNeeded();
    await page.evaluate(() => window.scrollBy(0, -200));
    await shot(page, `integrations-settings-line-he-${width}`, false);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await line
    .getByRole("link", { name: msg("he", "Receptionist.configuration.calendar.toIntegrations") })
    .click();
  await page.waitForURL(`${webUrl}${page_(id)}`);

  // Reconnected.
  await connect(page, id, "full", c("reconnect"), "reconnected");
  await expect(card(page)).toHaveAttribute("data-calendar-state", "connected");

  // Disconnect asks first; Escape and cancel leave it connected.
  await card(page)
    .getByRole("button", { name: c("disconnect"), exact: true })
    .click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText(c("dialog.title"));
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await shot(page, `integrations-disconnect-dialog-he-${width}`, false);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(card(page)).toHaveAttribute("data-calendar-state", "connected");

  // Both buttons are reachable from the keyboard (UX5).
  await page.goto(page_(id));
  await tabTo(page, c("check"));
  await tabTo(page, c("disconnect"));

  // While the disconnect runs (its server action held back here), the dialog is busy: Escape does not close it and
  // its cancel is off (m7). Then it ends: not connected, no notice left from the connect, the focus on the card.
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  const thisPage = (url: URL) => url.pathname === page_(id);
  await page.route(thisPage, async (route) => {
    if (route.request().method() === "POST") await held;
    await route.continue();
  });
  await page.keyboard.press("Enter");
  await dialog.getByRole("button", { name: c("dialog.confirm"), exact: true }).click();
  const confirm = dialog.getByRole("button", { name: c("dialog.confirm"), exact: true });
  await expect(confirm).toHaveAttribute("aria-busy", "true");
  await expect(
    dialog.getByRole("button", { name: c("dialog.cancel"), exact: true }),
  ).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeVisible();
  release();
  await expect(card(page)).toHaveAttribute("data-calendar-state", "not_connected");
  await page.unroute(thisPage);
  await expect(card(page).locator('[data-result="disconnected"]')).toHaveText(
    c("result.disconnected"),
  );
  await expect(buttons(card(page))).toHaveText([c("connect")]);
  await expect(card(page).locator("[data-notice]")).toHaveCount(0);
  expect(page.url()).not.toContain("calendar=");
  await expect(card(page).getByRole("heading", { level: 3 })).toBeFocused();
  await page.setViewportSize({ width: 390, height: 900 });
  await shot(page, "integrations-after-disconnect-he-390");
});

test("חיבורים: an operator reads the connected calendar and has no button", async ({
  page,
  browser,
}) => {
  const id = await newBusiness(page, "integrationsowner");
  await page.goto(page_(id));
  await connect(page, id, "full", c("connect"), "connected");

  const other = await browser.newContext({ baseURL: webUrl });
  const operator = await other.newPage();
  await operator.goto("/sign-up");
  await signUp(operator, emailOf("integrationsop"));
  await expect(operator).toHaveURL(`${webUrl}/businesses`);
  addMember(id, emailOf("integrationsop"), "operator");

  await operator.goto(page_(id));
  await expect(card(operator)).toHaveAttribute("data-calendar-state", "connected");
  await expect(card(operator)).toContainText(EMAIL);
  await expect(card(operator).locator("[data-read-only]")).toHaveText(c("readOnly"));
  await expect(operator.locator("main").getByRole("button")).toHaveCount(0);
  await expect(operator.locator("main form")).toHaveCount(0);
  await look(operator, "operator");
  await other.close();
});

// T318: the WhatsApp card, on the API's fake Graph (`WHATSAPP_GRAPH_FAKE=1`, see playwright.config.ts). The token the
// test types is what "Meta" answers: `fake-token` proves any number (shown as "Fake Salon" and `1555` with the id's last
// seven digits), `fake-token-refused` is Meta refusing it, `fake-token-down` Meta not answering, and an id that starts
// with `999` is not Meta's.
const w = (key: string, locale: Locale = "he") => msg(locale, `Integrations.whatsapp.${key}`);
const wa = (page: Page) => page.locator("[data-whatsapp-state]");
const TOKEN = "fake-token";
// A number id of its own for each test, round and run (Meta's ids are unique, and so is the database's: a number
// another test, round or earlier run left connected would be `number_taken`). 15 digits: a fixed start, six digits of
// this run's tag moved on by the round of `--repeat-each` (T341), and the test's own digit; the fake shows `1555` and
// the last seven, which `shownNumber` writes as the card does.
const numberIdOf = (own: number) => {
  const ofRound = (parseInt(runTag(), 16) + test.info().repeatEachIndex) % 1_000_000;
  return `10400000${String(ofRound).padStart(6, "0")}${own}`;
};
const shownNumber = (numberId: string) => {
  const last = numberId.slice(-7);
  return `+1 555-${last.slice(0, 3)}-${last.slice(3)}`;
};

async function submit(page: Page, numberId: string, token: string, button: string) {
  await wa(page).getByLabel(w("form.numberId"), { exact: true }).fill(numberId);
  await wa(page).getByLabel(w("form.token"), { exact: true }).fill(token);
  await wa(page).getByRole("button", { name: button, exact: true }).click();
}

test("חיבורים: connect the WhatsApp number, each refusal, check, reconnect, disconnect", async ({
  page,
}) => {
  const NUMBER_ID = numberIdOf(1);
  const id = await newBusiness(page, "waconnect");
  await page.goto(page_(id));
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");

  // Not connected: the form, the token a password field, and what she does once it is connected.
  await expect(wa(page)).toHaveAttribute("data-whatsapp-state", "not_connected");
  await expect(wa(page).getByLabel(w("form.token"), { exact: true })).toHaveAttribute(
    "type",
    "password",
  );
  await expect(wa(page).locator('[data-capabilities="later"]')).toContainText(w("can.lists"));
  await look(page, "whatsapp-not-connected");

  // Each refusal says so and stores nothing: the card stays as it was, the number's id is kept, the token field is empty.
  for (const [numberId, token, outcome] of [
    [NUMBER_ID, "fake-token-refused", "token_refused"],
    ["999000000000001", TOKEN, "number_not_found"],
    [NUMBER_ID, "fake-token-down", "unavailable"],
  ] as const) {
    await submit(page, numberId, token, w("connect"));
    await expect(wa(page).locator(`[data-result="${outcome}"]`)).toHaveText(
      w(`result.connect.${outcome}`),
    );
    // The answer takes the focus, and it is under the form's button, not below the page's other buttons.
    await expect(wa(page).locator(`[data-result="${outcome}"]`)).toBeFocused();
    await expect(wa(page)).toHaveAttribute("data-whatsapp-state", "not_connected");
    await expect(wa(page).getByLabel(w("form.numberId"), { exact: true })).toHaveValue(numberId);
    await expect(wa(page).getByLabel(w("form.token"), { exact: true })).toHaveValue("");
  }
  await look(page, "whatsapp-refused");

  // Meta answers for the number: connected, with the number as people read it and the name Meta shows.
  await submit(page, NUMBER_ID, TOKEN, w("connect"));
  await expect(wa(page)).toHaveAttribute("data-whatsapp-state", "connected");
  await expect(wa(page).locator("[data-number]")).toContainText("Fake Salon");
  await expect(wa(page).locator("[data-number]")).toContainText(shownNumber(NUMBER_ID));
  await expect(wa(page).locator(`[data-state-text]`)).toHaveText(w("stateText.connected"));
  await expect(wa(page).locator('[data-capabilities="now"]')).toContainText(w("can.booking"));
  for (const text of [w("cannot.voice"), w("cannot.after24"), w("cannot.appReplies")]) {
    await expect(wa(page)).toContainText(text);
  }
  await expect(buttons(wa(page))).toHaveText([w("check"), w("replaceToken"), w("disconnect")]);
  // The token is nowhere in the page, and the form is gone.
  await expect(wa(page).locator("form")).toHaveCount(1); // the check's own form
  expect(await page.content()).not.toContain(TOKEN);
  expect(page.url()).not.toContain(TOKEN);
  await look(page, "whatsapp-connected");

  // The check asks Meta (the fake) again and says the connection is fine.
  await wa(page)
    .getByRole("button", { name: w("check"), exact: true })
    .click();
  await expect(wa(page).locator('[data-result="checked"]')).toHaveText(w("result.checked.ok"));
  await expect(wa(page).locator('[data-result="checked"]')).toBeFocused();
  await expect(wa(page).locator("[data-last-check]")).toContainText(w("checkResult.ok"));

  // The token can be replaced while it still works: the same number (read only), a new token, the same proof.
  await wa(page)
    .getByRole("button", { name: w("replaceToken"), exact: true })
    .click();
  const fixed = wa(page).getByLabel(w("form.numberId"), { exact: true });
  await expect(fixed).toHaveValue(NUMBER_ID);
  await expect(fixed).toHaveAttribute("readonly", "");
  await look(page, "whatsapp-replace-token");
  await wa(page).getByLabel(w("form.token"), { exact: true }).fill("fake-token-refused");
  await wa(page)
    .getByRole("button", { name: w("reconnect"), exact: true })
    .click();
  await expect(wa(page).locator('[data-result="token_refused"]')).toHaveText(
    w("result.connect.token_refused"),
  );
  await expect(wa(page)).toHaveAttribute("data-whatsapp-state", "connected");
  await wa(page).getByLabel(w("form.token"), { exact: true }).fill("fake-token");
  await wa(page)
    .getByRole("button", { name: w("reconnect"), exact: true })
    .click();
  await expect(wa(page).locator('[data-result="reconnected"]')).toHaveText(
    w("result.connect.reconnected"),
  );
  await expect(wa(page).locator("form")).toHaveCount(1); // the form closed; the check's own form is left

  // In English (left to right).
  await page.goto(page_(id, "en"));
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(wa(page)).toContainText(w("status.connected", "en"));
  await look(page, "whatsapp-connected", "en", [1280]);

  // A check that found Meta refusing the token: the card says to reconnect, with the number's id kept in the form.
  whatsappNeedsReconnect(id);
  await page.goto(page_(id));
  await expect(wa(page)).toHaveAttribute("data-whatsapp-state", "needs_reconnect");
  await expect(wa(page)).toContainText(w("stateText.needs_reconnect"));
  await expect(wa(page)).toContainText(w("checkResult.token_refused"));
  await expect(wa(page).getByLabel(w("form.numberId"), { exact: true })).toHaveValue(NUMBER_ID);
  await expect(buttons(wa(page))).toHaveText([w("reconnect"), w("disconnect")]);
  await look(page, "whatsapp-needs-reconnect");

  // The number is fixed on a reconnect (another number is a disconnect first); the same number with a good token is a
  // reconnect.
  await expect(wa(page).getByLabel(w("form.numberId"), { exact: true })).toHaveAttribute(
    "readonly",
    "",
  );
  await wa(page).getByLabel(w("form.token"), { exact: true }).fill(TOKEN);
  await wa(page)
    .getByRole("button", { name: w("reconnect"), exact: true })
    .click();
  await expect(wa(page)).toHaveAttribute("data-whatsapp-state", "connected");
  await expect(wa(page).locator("[data-last-check]")).toContainText(w("checkResult.ok"));

  // Disconnect asks first; cancel leaves it connected; confirming makes it "not connected" and the focus goes to the
  // card's heading.
  await wa(page)
    .getByRole("button", { name: w("disconnect"), exact: true })
    .click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText(w("dialog.title"));
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await shot(page, `integrations-whatsapp-disconnect-dialog-he-${width}`, false);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await dialog.getByRole("button", { name: w("dialog.cancel"), exact: true }).click();
  await expect(wa(page)).toHaveAttribute("data-whatsapp-state", "connected");
  await wa(page)
    .getByRole("button", { name: w("disconnect"), exact: true })
    .click();
  await dialog.getByRole("button", { name: w("dialog.confirm"), exact: true }).click();
  await expect(wa(page)).toHaveAttribute("data-whatsapp-state", "not_connected");
  await expect(wa(page).locator('[data-result="disconnected"]')).toHaveText(
    w("result.disconnected"),
  );
  await expect(wa(page).getByRole("heading", { level: 3 })).toBeFocused();
  // The number can be connected again.
  await submit(page, NUMBER_ID, TOKEN, w("connect"));
  await expect(wa(page)).toHaveAttribute("data-whatsapp-state", "connected");
});

test("חיבורים: an operator reads the connected WhatsApp number and has no form or button", async ({
  page,
  browser,
}) => {
  const NUMBER_ID = numberIdOf(2);
  const id = await newBusiness(page, "waowner");
  await page.goto(page_(id));
  await submit(page, NUMBER_ID, TOKEN, w("connect"));
  await expect(wa(page)).toHaveAttribute("data-whatsapp-state", "connected");

  const other = await browser.newContext({ baseURL: webUrl });
  const operator = await other.newPage();
  await operator.goto("/sign-up");
  await signUp(operator, emailOf("waop"));
  await expect(operator).toHaveURL(`${webUrl}/businesses`);
  addMember(id, emailOf("waop"), "operator");

  await operator.goto(page_(id));
  await expect(wa(operator)).toHaveAttribute("data-whatsapp-state", "connected");
  await expect(wa(operator)).toContainText(shownNumber(NUMBER_ID));
  await expect(wa(operator).locator("[data-read-only]")).toHaveText(w("readOnly"));
  await expect(wa(operator).getByRole("button")).toHaveCount(0);
  await expect(wa(operator).locator("form")).toHaveCount(0);
  await look(operator, "whatsapp-operator");
  await other.close();
});
