/* global console, process, document, fetch, setTimeout, window */
// Verifier's screenshots (T092 C1): he and en, 390 and 1280 px, real Chromium, own servers.
// WEB = next start (3092), WEB_DOWN = next start whose Supabase URL is unreachable (3094).
// Prints no token, code, flow id or cookie value.
import { execFileSync } from "node:child_process";
import { mkdirSync, appendFileSync, writeFileSync, readFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const WEB = "http://127.0.0.1:3092";
const WEB_DOWN = "http://127.0.0.1:3094";
const MAILPIT = "http://127.0.0.1:54324";
const RUN = process.env.RUN; // 8 hex
const PREFIX = `t092-v${RUN}-`;
const OUT = "tasks/evidence/T092/verifier/shots";
const LOG = "tasks/evidence/T092/verifier/screens-log.txt";
mkdirSync(OUT, { recursive: true });
writeFileSync(LOG, "");
const log = (l) => { console.log(l); appendFileSync(LOG, l + "\n"); };
const msgs = { he: JSON.parse(readFileSync("apps/web/messages/he.json", "utf8")), en: JSON.parse(readFileSync("apps/web/messages/en.json", "utf8")) };
const m = (loc, key) => { const [a, b] = key.split("."); return msgs[loc][a][b]; };
const sql = (s) => execFileSync("docker", ["exec", "-i", "supabase_db_ai_recepcionist", "psql", "-U", "postgres", "-d", "postgres", "-X", "-q", "-At"], { input: s, encoding: "utf8" }).trim();
const makeUser = (email, pw) => sql(`
with u as (insert into auth.users (instance_id,id,aud,role,email,encrypted_password,email_confirmed_at,confirmation_token,recovery_token,email_change_token_new,email_change,email_change_token_current,reauthentication_token,phone_change,phone_change_token,raw_app_meta_data,raw_user_meta_data,created_at,updated_at)
values ('00000000-0000-0000-0000-000000000000',gen_random_uuid(),'authenticated','authenticated','${email}',extensions.crypt('${pw}', extensions.gen_salt('bf')),now(),'','','','','','','','','{"provider":"email","providers":["email"]}','{}',now(),now()) returning id,email)
insert into auth.identities (provider_id,user_id,identity_data,provider,created_at,updated_at,last_sign_in_at) select id::text,id,jsonb_build_object('sub',id::text,'email',email,'email_verified',true),'email',now(),now(),now() from u;`);
async function linkFor(address) {
  const q = encodeURIComponent(`to:"${address}"`);
  for (let i = 0; i < 40; i++) {
    const r = await (await fetch(`${MAILPIT}/api/v1/search?query=${q}`)).json();
    if (r.messages.length >= 1) {
      const full = await (await fetch(`${MAILPIT}/api/v1/message/${r.messages[0].ID}`)).json();
      const mm = full.HTML.match(/href="(https?:\/\/[^"]*\/auth\/v1\/verify[^"]*)"/);
      return mm[1].replaceAll("&amp;", "&");
    }
    await new Promise((r) => setTimeout(r, 300));
  }
  throw new Error("no mail");
}
async function deleteMail(address) {
  const q = encodeURIComponent(`to:"${address}"`);
  await fetch(`${MAILPIT}/api/v1/search?query=${q}`, { method: "DELETE" });
}
const users = [];
const browser = await chromium.launch();
const snap = async (page, name) => {
  await page.screenshot({ path: `${OUT}/${name}.png` });
  const o = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth, dir: document.documentElement.dir, lang: document.documentElement.lang }));
  log(`${name}: dir=${o.dir} lang=${o.lang} scrollWidth=${o.sw} innerWidth=${o.iw} overflow=${o.sw > o.iw}`);
};
try {
  let n = 0;
  for (const loc of ["he", "en"]) {
    const px = loc === "he" ? "" : "/en";
    for (const width of [390, 1280]) {
      n += 1;
      const email = `${PREFIX}s${n}@example.com`;
      const oldPw = `Old-s${n}-Pw-${RUN}`;
      const newPw = `New-s${n}-Pw-${RUN}`;
      makeUser(email, oldPw); users.push(email);
      const tag = `${loc}-${width}`;
      const ctx = await browser.newContext({ viewport: { width, height: 800 }, locale: loc === "he" ? "he-IL" : "en-US" });
      const page = await ctx.newPage();
      // sign-in with the new link
      await page.goto(`${WEB}${px}/sign-in`);
      await page.getByRole("link", { name: m(loc, "SignIn.forgotPassword") }).waitFor();
      await snap(page, `signin-${tag}`);
      // forgot: link notice and unavailable notice
      await page.goto(`${WEB}${px}/forgot-password?error=link`);
      await page.getByText(m(loc, "ForgotPassword.linkInvalid")).waitFor();
      await snap(page, `forgot-${tag}-link-notice`);
      await page.goto(`${WEB_DOWN}${px}/forgot-password?error=unavailable`);
      await page.getByText(m(loc, "AuthErrors.resetUnavailable")).waitFor();
      await snap(page, `forgot-${tag}-unavailable-notice`);
      // forgot: ask, sent state with the 5-minute sentence
      await page.goto(`${WEB}${px}/forgot-password`);
      await page.getByLabel(m(loc, "SignIn.email")).fill(email);
      await page.getByRole("button", { name: m(loc, "ForgotPassword.submit") }).click();
      const sent = page.getByRole("status").filter({ hasText: email });
      await sent.waitFor();
      log(`forgot-${tag}-sent text has "5": ${/5/.test(await sent.innerText())}`);
      await snap(page, `forgot-${tag}-sent`);
      // emailed link, same browser
      const link = await linkFor(email);
      try { await page.goto(link); } catch { throw new Error("opening the emailed link failed (URL not printed)"); }
      await page.waitForURL(`${WEB}${px}/reset-password`);
      log(`reset-${tag}: URL after the link is ${page.url()} (no fragment: ${!page.url().includes("#")})`);
      await page.getByText(email).waitFor();
      await snap(page, `reset-${tag}-empty`);
      const pw = page.getByLabel(m(loc, "ResetPassword.newPassword"));
      const save = page.getByRole("button", { name: m(loc, "ResetPassword.submit") });
      await pw.fill("abc1234"); await save.click();
      await page.getByRole("alert").filter({ hasText: /.+/ }).waitFor();
      await page.waitForTimeout(400);
      await snap(page, `reset-${tag}-weak-password`);
      await pw.fill(oldPw); await save.click();
      await page.getByRole("alert").filter({ hasText: m(loc, "AuthErrors.samePassword") }).waitFor();
      await page.waitForTimeout(400);
      await snap(page, `reset-${tag}-same-password`);
      await page.route("**/reset-password", async (r) => { if (r.request().method() === "POST") await new Promise((x) => setTimeout(x, 1500)); await r.continue(); });
      await pw.fill(newPw); await save.click();
      await page.getByText(m(loc, "ResetPassword.submitting")).first().waitFor();
      await page.waitForTimeout(400);
      await snap(page, `reset-${tag}-pending`);
      await page.getByRole("status").filter({ hasText: m(loc, "ResetPassword.done") }).waitFor();
      await page.unroute("**/reset-password");
      await snap(page, `reset-${tag}-done`);
      // Auth unavailable: same cookies (host is the same), a server whose Auth cannot be reached
      await page.goto(`${WEB_DOWN}${px}/reset-password`);
      await page.getByRole("alert").filter({ hasText: m(loc, "AuthErrors.resetUnavailable") }).waitFor();
      const back = await page.getByRole("link", { name: m(loc, "ForgotPassword.backToSignIn").replace(/<\/?link>/g, "") }).count();
      log(`reset-${tag}-unavailable: back-to-sign-in link count=${back}`);
      await snap(page, `reset-${tag}-unavailable`);
      await ctx.close();
    }
  }
} finally {
  await browser.close();
  for (const a of users) await deleteMail(a);
  sql(`delete from auth.users where email like '${PREFIX}%';`);
  log(`CLEANUP: users left ${sql(`select count(*) from auth.users where email like '${PREFIX}%';`)}`);
}
