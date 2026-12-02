/* global console, getComputedStyle, process, document, fetch, setTimeout */
// Verifier's screenshots (T092 C1): he and en, 390 and 1280 px, real Chromium, own servers.
// WEB = next start (3092), WEB_DOWN = next start whose Supabase URL is unreachable (3094).
// Prints no token, code, flow id or cookie value.
import { execFileSync } from "node:child_process";
import { mkdirSync, appendFileSync, writeFileSync, readFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const WEB = "http://127.0.0.1:3092";
const MAILPIT = "http://127.0.0.1:54324";
const RUN = process.env.RUN; // 8 hex
const PREFIX = `t092-v${RUN}-`;
const OUT = "tasks/evidence/T092/verifier/shots";
const LOG = "tasks/evidence/T092/verifier/keyboard-log.txt";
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
const order = async (page, n) => { const out=[]; for (let i=0;i<n;i++){ await page.keyboard.press("Tab"); out.push(await page.evaluate(()=>{const e=document.activeElement; const cs=getComputedStyle(e); return `${e.tagName.toLowerCase()}${e.id?"#"+e.id:""}${e.getAttribute("type")?"[type="+e.getAttribute("type")+"]":""} ring=${cs.outlineStyle!=="none"&&cs.outlineWidth!=="0px"||cs.boxShadow!=="none"}`;})); } return out; };
try {
  for (const loc of ["he","en"]) {
    const px = loc==="he"?"":"/en";
    const email = `${PREFIX}k${loc}@example.com`; makeUser(email, `Old-k-Pw-${RUN}`); users.push(email);
    const ctx = await browser.newContext({ viewport:{width:1280,height:800}, locale: loc==="he"?"he-IL":"en-US" });
    const page = await ctx.newPage();
    await page.goto(`${WEB}${px}/sign-in`);
    log(`sign-in ${loc} Tab order: ${(await order(page,6)).join(" -> ")}`);
    await page.goto(`${WEB}${px}/forgot-password`);
    await page.getByLabel(m(loc,"SignIn.email")).fill(email);
    await page.keyboard.press("Enter");
    await page.getByRole("status").filter({hasText: email}).waitFor();
    const link = await linkFor(email);
    try { await page.goto(link); } catch { throw new Error("link failed (URL not printed)"); }
    await page.waitForURL(`${WEB}${px}/reset-password`);
    await page.evaluate(()=>document.activeElement?.blur());
    log(`reset ${loc} Tab order: ${(await order(page,4)).join(" -> ")}`);
    // keyboard-only: type a 73-byte ASCII password then Enter (too long)
    await page.getByLabel(m(loc,"ResetPassword.newPassword")).fill("a".repeat(73));
    await page.keyboard.press("Enter");
    await page.getByRole("alert").filter({hasText:/.+/}).waitFor();
    log(`reset ${loc} 73-char password + Enter: alert="${(await page.getByRole("alert").filter({hasText:/.+/}).innerText()).trim()}" ; focus back in field: ${await page.evaluate(()=>document.activeElement?.id)}`);
    await page.getByLabel(m(loc,"ResetPassword.newPassword")).fill(`New-k-Pw-${RUN}`);
    await page.keyboard.press("Enter");
    await page.getByRole("status").filter({hasText:m(loc,"ResetPassword.done")}).waitFor();
    log(`reset ${loc} done: focus on role=${await page.evaluate(()=>document.activeElement?.getAttribute("role"))}; Tab -> ${(await order(page,1)).join()}`);
    await ctx.close();
  }
} finally {
  await browser.close();
  for (const a of users) await deleteMail(a);
  sql(`delete from auth.users where email like '${PREFIX}%';`);
  log(`CLEANUP: users left ${sql(`select count(*) from auth.users where email like '${PREFIX}%';`)}`);
}
