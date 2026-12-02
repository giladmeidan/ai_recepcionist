/* global console, process, fetch, setTimeout, document, getComputedStyle */
// T092 C1: screenshots of the new screens and the Tab order, in Hebrew and English, at 390 and 1280
// px, driven through a real Chromium against a running `next start` (WEB), plus a second server whose
// Supabase URL is unreachable (WEB_DOWN) for the "Auth unavailable" card. Test users are
// `t092-<run>-...@example.com`, deleted at the end with their Mailpit messages (one search per
// address). Prints no token, code, flow id or cookie value.
//
// usage (from the repo root): node tasks/evidence/T092/tools/screenshots.mjs
import { execFileSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const WEB = process.env.WEB ?? "http://127.0.0.1:3092";
const WEB_DOWN = process.env.WEB_DOWN ?? "http://127.0.0.1:3093";
const MAILPIT = "http://127.0.0.1:54324";
const OUT = "tasks/evidence/T092";
const DB = "supabase_db_ai_recepcionist";
const RUN = process.env.RUN ?? randomBytes(4).toString("hex");
const messages = {
  he: JSON.parse(await (await import("node:fs/promises")).readFile("apps/web/messages/he.json", "utf8")),
  en: JSON.parse(await (await import("node:fs/promises")).readFile("apps/web/messages/en.json", "utf8")),
};

mkdirSync(OUT, { recursive: true });
const LOG = `${OUT}/screens-log.txt`;
writeFileSync(LOG, "");
const log = (line) => {
  console.log(line);
  appendFileSync(LOG, `${line}\n`);
};

function sql(statement) {
  return execFileSync(
    "docker",
    ["exec", "-i", DB, "psql", "-U", "postgres", "-d", "postgres", "-X", "-q", "-At"],
    { input: statement, encoding: "utf8" },
  ).trim();
}

const emailOf = (name) => `t092-${RUN}-${name}@example.com`;

function makeUser(email, password) {
  if (!/^t092-[0-9a-f]{8}-[a-z0-9]+@example\.com$/.test(email)) throw new Error("bad address");
  sql(`
with u as (
  insert into auth.users (instance_id,id,aud,role,email,encrypted_password,
    email_confirmed_at,confirmation_token,recovery_token,email_change_token_new,email_change,
    email_change_token_current,reauthentication_token,phone_change,phone_change_token,
    raw_app_meta_data,raw_user_meta_data,created_at,updated_at)
  values ('00000000-0000-0000-0000-000000000000',gen_random_uuid(),'authenticated',
    'authenticated','${email}',extensions.crypt('${password}', extensions.gen_salt('bf')),now(),
    '','','','','','','','','{"provider":"email","providers":["email"]}','{}',now(),now())
  returning id,email)
insert into auth.identities (provider_id,user_id,identity_data,provider,created_at,updated_at,
  last_sign_in_at)
select id::text,id,jsonb_build_object('sub',id::text,'email',email,'email_verified',true),
  'email',now(),now(),now() from u;`);
}

async function mailTo(address) {
  const query = encodeURIComponent(`to:"${address}"`);
  for (let i = 0; i < 40; i += 1) {
    const found = await (await fetch(`${MAILPIT}/api/v1/search?query=${query}`)).json();
    if (found.messages.length > 0) return found.messages;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error("no mail arrived");
}

async function linkTo(address) {
  const [first] = await mailTo(address);
  const full = await (await fetch(`${MAILPIT}/api/v1/message/${first.ID}`)).json();
  const found = /href="(https?:\/\/[^"]*\/auth\/v1\/verify[^"]*)"/.exec(full.HTML);
  if (!found) throw new Error("no link");
  return found[1].replaceAll("&amp;", "&");
}

async function deleteMail(address) {
  await fetch(`${MAILPIT}/api/v1/search?query=${encodeURIComponent(`to:"${address}"`)}`, {
    method: "DELETE",
  });
}

const msg = (locale, key, values = {}) => {
  let node = messages[locale];
  for (const part of key.split(".")) node = node[part];
  return node
    .replace(/<(\w+)>(.*?)<\/\1>/g, "$2")
    .replace(/\{(\w+)\}/g, (_, name) => values[name]);
};

async function snap(page, name, width) {
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: true });
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  log(`${overflow <= 0 ? "ok  " : "OVER"} ${name}.png (${width}px): horizontal overflow ${overflow}px`);
}

async function tabOrder(page, label, presses) {
  const seen = [];
  for (let i = 0; i < presses; i += 1) {
    await page.keyboard.press("Tab");
    seen.push(
      await page.evaluate(() => {
        const el = document.activeElement;
        const ring = getComputedStyle(el);
        const name =
          el.getAttribute("aria-label") ||
          el.textContent?.trim() ||
          el.getAttribute("name") ||
          el.tagName;
        return `${el.tagName.toLowerCase()} "${name.slice(0, 40)}" outline=${ring.outlineStyle} ${ring.outlineWidth} visible=${el.matches(":focus-visible")}`;
      }),
    );
  }
  appendFileSync(`${OUT}/tab-order.txt`, `${label}\n${seen.map((s, i) => `  ${i + 1}. ${s}`).join("\n")}\n\n`);
  log(`tab order recorded: ${label}`);
}

const browser = await chromium.launch();
const users = [];
writeFileSync(`${OUT}/tab-order.txt`, "");

try {
  for (const locale of ["he", "en"]) {
    const prefix = locale === "en" ? "/en" : "";
    for (const width of [390, 1280]) {
      const tag = `${locale}-${width}`;
      if (process.env.ONLY && process.env.ONLY !== tag) continue;
      const email = emailOf(`${locale}${width}`);
      const password = `Pw-${randomBytes(8).toString("hex")}`;
      makeUser(email, password);
      users.push(email);

      const context = await browser.newContext({
        viewport: { width, height: 900 },
        locale: locale === "he" ? "he-IL" : "en-US",
      });
      const page = await context.newPage();

      // The way in: sign-in with the new link; the Tab order, and the ring on the link.
      await page.goto(`${WEB}${prefix}/sign-in`);
      await snap(page, `signin-${tag}-forgot-link`, width);
      if (width === 1280) {
        await tabOrder(page, `sign-in ${locale}: email, password, submit, forgot, sign-up (from the top)`, 6);
        await page.goto(`${WEB}${prefix}/sign-in`);
        for (let i = 0; i < 5; i += 1) await page.keyboard.press("Tab");
        await page.screenshot({ path: `${OUT}/signin-${tag}-focus-ring-on-forgot-link.png` });
        log(`focus ring on the forgot link: signin-${tag}-focus-ring-on-forgot-link.png`);
      }

      // The notice a rejected link leaves, then the request and its sent state.
      await page.goto(`${WEB}${prefix}/forgot-password?error=link`);
      await snap(page, `forgot-${tag}-link-notice`, width);
      await page.goto(`${WEB}${prefix}/forgot-password?error=unavailable`);
      await snap(page, `forgot-${tag}-unavailable-notice`, width);
      await page.getByLabel(msg(locale, "SignIn.email")).fill(email);
      await page.getByRole("button", { name: msg(locale, "ForgotPassword.submit") }).click();
      await page
        .getByRole("status")
        .filter({ hasText: email })
        .waitFor({ state: "visible" });
      await snap(page, `forgot-${tag}-sent`, width);

      // The emailed link, opened in this browser: the reset form.
      await page.goto(await linkTo(email));
      await page.waitForURL(`${WEB}${prefix}/reset-password`);
      await snap(page, `reset-${tag}-empty`, width);
      if (width === 1280) {
        await page.goto(`${WEB}${prefix}/reset-password`);
        await tabOrder(page, `reset ${locale}: language switch, password, submit (from the top)`, 3);
        await page.screenshot({ path: `${OUT}/reset-${tag}-focus-ring-on-submit.png` });
      }
      await page.goto(`${WEB}${prefix}/reset-password`);

      const field = page.getByLabel(msg(locale, "ResetPassword.newPassword"));
      const save = page.getByRole("button", { name: msg(locale, "ResetPassword.submit") });
      await field.fill("1234567");
      await save.click();
      await page.getByRole("alert").filter({ hasText: /\S/ }).first().waitFor();
      await snap(page, `reset-${tag}-weak-password`, width);
      await field.fill(password);
      await save.click();
      await page
        .getByRole("alert")
        .filter({ hasText: msg(locale, "AuthErrors.samePassword") })
        .waitFor();
      await snap(page, `reset-${tag}-same-password`, width);

      // Pending: the server action's POST is held for a while so the state can be caught.
      let release;
      const held = new Promise((resolve) => {
        release = resolve;
      });
      await page.route("**/reset-password", async (route) => {
        if (route.request().method() === "POST") await held;
        await route.continue();
      });
      await field.fill(`New-${randomBytes(8).toString("hex")}`);
      await save.click();
      await page.getByText(msg(locale, "ResetPassword.submitting")).first().waitFor();
      // Let the 150 ms border-color transition finish, so the shot shows the settled pending state.
      await page.waitForTimeout(400);
      const pendingField = await field.evaluate((el) => ({
        invalid: el.getAttribute("aria-invalid"),
        border: getComputedStyle(el).borderColor,
        described: el.getAttribute("aria-describedby")?.split(" ").length,
      }));
      log(`pending field: ${JSON.stringify(pendingField)}`);
      await snap(page, `reset-${tag}-pending`, width);
      release();

      await page
        .getByRole("status")
        .filter({ hasText: msg(locale, "ResetPassword.done") })
        .waitFor();
      await page.unroute("**/reset-password");
      await snap(page, `reset-${tag}-done`, width);
      if (width === 1280) {
        const holder = await page.evaluate(
          () => `${document.activeElement?.tagName.toLowerCase()} role=${document.activeElement?.getAttribute("role")}`,
        );
        appendFileSync(`${OUT}/tab-order.txt`, `done ${locale}: focus when the message appears: ${holder}\n`);
        await tabOrder(page, `done ${locale}: one Tab from the message reaches Continue`, 1);
        await page.screenshot({ path: `${OUT}/reset-${tag}-done-focus-ring-on-continue.png` });
      }

      // Auth unavailable: the same session cookie, a server whose Auth cannot be reached.
      await page.goto(`${WEB_DOWN}${prefix}/reset-password`);
      await page.getByRole("alert").filter({ hasText: msg(locale, "AuthErrors.resetUnavailable") }).waitFor();
      await snap(page, `reset-${tag}-unavailable`, width);

      await context.close();
    }
  }
} finally {
  await browser.close();
  for (const address of users) await deleteMail(address);
  sql(`delete from auth.users where email like 't092-${RUN}-%';`);
  const left = sql(`select count(*) from auth.users where email like 't092-${RUN}-%';`);
  log(`CLEANUP: run ${RUN}: users left ${left}`);
}
