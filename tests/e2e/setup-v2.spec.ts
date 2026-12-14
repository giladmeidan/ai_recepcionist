import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { addMember, emailOf, runTag } from "./support/admin-sql";
import { accessToken, callApi } from "./support/api";
import { randomPassword, signUp } from "./support/auth";
import { msg } from "./support/messages";
import { ports, webV2Url } from "./support/ports";
import { shot } from "./support/shots";
import { suggestFacts } from "./support/suggestions";

// T233 step 8, the setup screen with the v2 turn on (project `chromium-v2`: the API there has `SETUP_AGENT_V2=1`,
// `playwright.config.ts`; the scripted model of `support/chat_api.py` answers the reply call by its prompt version).
// A no-question reply shows no open question under it and no end card; a reply names what was recorded; a refused
// reply shows the catalog's hint; a viewer has no composer. T235 adds the owner's decline (Q4) and rule C: an offer
// in code's line, a bare "כן", the stage line, the row, and two tabs. Three sign-ups in all: two owners and the viewer
// (the shared Auth rate is about 30 in five minutes). T237 adds the chapters' end: the reply that asks nothing with the
// end card and the message box under it, and a question of another chapter (a fourth sign-up).

test.setTimeout(180_000);

const s = (key: string, values?: Record<string, string>) => msg("he", `Setup.${key}`, values);
const hint = (id: string) => msg("he", `Catalog.${id}.hint`);

type Turn = {
  turn: number;
  reply: string | null;
  asked: string | null;
  fallback?: string | null;
  changes: unknown[];
};
type View = { turns: Turn[]; open_question: { requirement: string } | null };

const api = (id: string) => `/v1/businesses/${id}`;
// Read from the v2 API: the open question is the flag's (`callApi` reaches the flag-off API, which reads it as v1 does).
async function viewOf(page: Page, id: string): Promise<View> {
  const response = await fetch(`http://127.0.0.1:${ports.apiV2}${api(id)}/onboarding/messages`, {
    headers: { authorization: `Bearer ${await accessToken(page)}` },
  });
  if (!response.ok) throw new Error(`GET messages answered ${response.status}`);
  return (await response.json()) as View;
}

function screen(page: Page) {
  return {
    chat: page.getByRole("region", { name: s("chatLabel") }),
    composer: page.getByLabel(s("composerLabel")),
    echoes: page.getByRole("region", { name: s("echo.title") }),
    end: page.locator('[data-card="end"]'),
  };
}

// Sends an answer and waits for its turn to end: the composer is free again.
async function answer(page: Page, text: string) {
  const { composer } = screen(page);
  await composer.fill(text);
  await composer.press("Enter");
  await expect(page.getByRole("button", { name: s("send") })).toBeVisible();
  await expect(page.getByText(s("writing"))).toHaveCount(0);
}

// The button is fully in the window and ends above the message box's top edge: nothing of the card is hidden under it.
async function expectAboveComposer(page: Page, button: Locator, composer: Locator) {
  await expect(button).toBeInViewport({ ratio: 1 });
  const [below, box] = await Promise.all([button.boundingBox(), composer.boundingBox()]);
  expect(
    below!.y + below!.height,
    "the end card's button ends above the message box",
  ).toBeLessThanOrEqual(box!.y);
}

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
}

// The words of code's sentences are the template's (the API cannot read the web's messages): the e2e reads them from there.
const CONFIRM = (
  JSON.parse(
    readFileSync(
      path.resolve(__dirname, "../../packages/domain-schemas/salon-template.json"),
      "utf8",
    ),
  ) as { confirm: { not_applied: string; lead_in: string } }
).confirm;

const price = (name: string, amount: string) => ({
  name,
  price_kind: "fixed",
  price_amount: amount,
});
const SITE = {
  source: "website",
  source_name: "dana-salon.example",
  source_place: "https://dana-salon.example/prices",
} as const;

// A business that has started the setup and has no sources, as the first test makes it.
async function newSetup(page: Page, who: string): Promise<string> {
  await page.goto("/sign-up");
  await signUp(page, emailOf(who), randomPassword());
  await expect(page).toHaveURL(`${webV2Url}/businesses`);
  const { id } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: `מספרת אישורים ${runTag()}`,
    time_zone: "Asia/Jerusalem",
    category: "hair_salon",
  });
  await callApi(page, "POST", `${api(id)}/onboarding/session`);
  await callApi(page, "POST", `${api(id)}/onboarding/session/sources`, { has_sources: false });
  return id;
}

let businessId = "";

// The business chapter with one question left (the city): the other five of its items are put off, so the owner's next
// answer is the chapter's last (T237).
async function oneLeftInBusiness(page: Page, id: string) {
  for (const requirement of [
    "location.phone",
    "location.street",
    "location.website",
    "location.email",
    "location.arrival_notes",
  ]) {
    await callApi(page, "POST", `${api(id)}/onboarding/session/skip`, { requirement });
  }
  // The hours are in too, so "ממשיכים" goes to the services chapter, which has few questions: with the week's seven a
  // chapter fills the reply's six candidates and no other part's is listed (design 4.6 rule 2).
  await callApi(page, "PUT", `${api(id)}/brain/weekly-hours`, {
    days: [0, 1, 2, 3, 4, 5, 6].map((weekday) =>
      weekday === 6
        ? { weekday, is_closed: true }
        : { weekday, is_closed: false, opens_at: "09:00", closes_at: "18:00" },
    ),
  });
}

test.describe.serial("setup with the v2 turn", () => {
  test("a no-question reply, a reply naming what was recorded, a refused reply", async ({
    page,
  }) => {
    await page.goto("/sign-up");
    await signUp(page, emailOf("setupvowner"), randomPassword());
    await expect(page).toHaveURL(`${webV2Url}/businesses`);
    const { id } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
      name: `מספרת גרסה שנייה ${runTag()}`,
      time_zone: "Asia/Jerusalem",
      category: "hair_salon",
    });
    businessId = id;
    // The session as the first chapter's "אין לי, נמשיך" leaves it: in the business chapter, no sources.
    await callApi(page, "POST", `${api(id)}/onboarding/session`);
    await callApi(page, "POST", `${api(id)}/onboarding/session/sources`, { has_sources: false });
    const view = screen(page);
    const first = (await viewOf(page, id)).open_question!.requirement;

    await page.goto(`/businesses/${id}/setup`);
    await expect(view.chat).toContainText(hint(first));

    // 1. "תודה": answered with text and no question. The question that stands is not drawn again under the answer
    // and the chapter is not done: no end card. Nothing was recorded.
    await answer(page, "תודה");
    await expect(view.chat).toContainText("בבקשה, ממשיכים כשתרצו.");
    await expect(view.chat).not.toContainText(hint(first));
    await expect(view.end).toHaveCount(0);
    await expect(view.echoes).toHaveCount(0);
    const thanked = await viewOf(page, id);
    expect(thanked.turns.at(-1)).toMatchObject({ asked: null, changes: [] });
    expect(thanked.turns.at(-1)!.reply).toBeTruthy();
    expect(thanked.turns.at(-1)!.fallback ?? null).toBeNull();
    expect(thanked.open_question?.requirement).toBe(first);
    await shot(page, "setup-v2-no-question-he-1280");
    await page.setViewportSize({ width: 375, height: 812 });
    await expect(view.chat).toContainText("בבקשה, ממשיכים כשתרצו.");
    await shot(page, "setup-v2-no-question-he-375");
    await noSidewaysScroll(page);
    await page.setViewportSize({ width: 1280, height: 720 });
    // A reload draws the same: the server's open question is still there, the bubble is still not.
    await page.reload();
    await expect(view.chat).toContainText("בבקשה, ממשיכים כשתרצו.");
    await expect(view.chat).not.toContainText(hint(first));
    await expect(view.end).toHaveCount(0);

    // 2. A reply that names what was recorded: the row it was told about, then the next question.
    await answer(page, "אנחנו בחולון");
    await expect(view.chat).toContainText("נרשם: העיר חולון.");
    await expect(view.echoes.first()).toContainText("חולון");
    const named = (await viewOf(page, id)).turns.at(-1)!;
    expect(named.changes).toHaveLength(1);
    expect(named.asked).not.toBeNull();
    expect(named.fallback ?? null).toBeNull();

    // 3. A reply that claims a row the turn did not write is refused by code: the text never shows, the catalog's hint
    // for what was asked does, and nothing was recorded.
    await answer(page, "בדיקת סירוב");
    const refused = (await viewOf(page, id)).turns.at(-1)!;
    expect(refused).toMatchObject({ reply: null, fallback: "ungrounded", changes: [] });
    await expect(view.chat).not.toContainText("נרשם גם פן");
    await expect(view.chat).toContainText(hint(refused.asked!));
    // Once, under the refused turn: the question's hint is not drawn again as the open one.
    await expect(view.chat.getByText(hint(refused.asked!), { exact: true })).toHaveCount(1);

    // 4. T234 Q4: a topic the owner declines is heard (the answer says so), passed, and not asked again.
    await answer(page, "אני לא רוצה לתת אימייל");
    await expect(view.chat).toContainText("בסדר, לא נשאל על אימייל.");
    const session = await callApi<{ passed: string[]; skipped: string[] }>(
      page,
      "GET",
      `${api(id)}/onboarding/session`,
    );
    expect([...session.passed, ...session.skipped]).toContain("location.email");
    expect((await viewOf(page, id)).open_question?.requirement).not.toBe("location.email");
    await shot(page, "setup-v2-decline-he-1280");
  });

  test("a viewer reads the setup and has no composer", async ({ browser }) => {
    expect(businessId, "the owner's test ran first").not.toBe("");
    const other = await browser.newContext({ baseURL: webV2Url });
    const viewer = await other.newPage();
    await viewer.goto("/sign-up");
    await signUp(viewer, emailOf("setupvviewer"), randomPassword());
    await expect(viewer).toHaveURL(`${webV2Url}/businesses`);
    addMember(businessId, emailOf("setupvviewer"), "viewer");
    await viewer.goto(`/businesses/${businessId}/setup`);
    const view = screen(viewer);
    await expect(view.chat).toContainText("בדיקת סירוב");
    await expect(view.composer).toHaveCount(0);
    await expect(viewer.getByRole("button", { name: s("send") })).toHaveCount(0);
    await expect(viewer.getByText(s("readOnly"))).toBeVisible();
    await other.close();
  });

  // T235: rule C. Code writes the line ("...לאשר?") under a short lead-in; a bare "כן" approves exactly that suggestion
  // if the page shows the newest reply. A tab that is behind approves nothing; the same word from the tab that is
  // current does.
  test("an offer, a bare yes, and a tab that is behind", async ({ page }) => {
    const id = await newSetup(page, "setupvconfirm");
    await suggestFacts(page, id, [
      {
        ...SITE,
        kind: "service",
        fields: price("תספורת גברים", "70.00"),
        quote: "תספורת גברים 70",
      },
      { ...SITE, kind: "service", fields: price("גוונים", "300.00"), quote: "גוונים 300" },
    ]);
    const view = screen(page);
    const servicesOf = async () =>
      (
        await callApi<{ services: { name: string }[] }>(page, "GET", `${api(id)}/brain`)
      ).services.map((one) => one.name);
    const first = "תספורת גברים: מחיר 70 ₪ (מהאתר). לאשר?";
    const second = "גוונים: מחיר 300 ₪ (מהאתר). לאשר?";

    await page.goto(`/businesses/${id}/setup`);
    // 1. The offer: the model's lead-in, then code's line on its own line, the oldest suggestion first.
    await answer(page, "שלום");
    // the lead-in is code's (template data), never the model's words (T235 S1)
    await expect(view.chat).toContainText(CONFIRM.lead_in);
    // under an offer the composer says a "כן" is enough (U2), and code's line is its own Hebrew block (U3)
    await expect(view.composer).toHaveAttribute("placeholder", s("composerPlaceholderOffer"));
    await expect(view.chat.locator('p[dir="rtl"]', { hasText: first })).toBeVisible();
    await expect(view.chat.getByText(first)).toBeVisible();
    // The owner answers by typing: no "not now" under an offer (it would read as "no" to it).
    await expect(page.getByRole("button", { name: s("skip") })).toHaveCount(0);
    const offered = (await viewOf(page, id)).turns.at(-1)!;
    expect(offered.asked).toBeNull();
    expect(offered.reply).toMatch(/\n/);
    expect(offered.reply!.split("\n").at(-1)).toBe(first);
    await shot(page, "setup-v2-offer-he-1280");
    await page.setViewportSize({ width: 375, height: 812 });
    await expect(view.chat.getByText(first)).toBeVisible();
    await shot(page, "setup-v2-offer-he-375");
    await noSidewaysScroll(page);
    await page.setViewportSize({ width: 1280, height: 720 });

    // 2. A second tab opens now: it shows this offer as the newest reply.
    const behind = await page.context().newPage();
    await behind.goto(`/businesses/${id}/setup`);
    await expect(screen(behind).chat.getByText(first)).toBeVisible();

    // 3. The first tab goes on with something else; the next offer is the other suggestion (the first one rests).
    await answer(page, "עוד משהו");
    await expect(view.chat.getByText(second)).toBeVisible();

    // 4. The tab that is behind says "כן": it shows the offer of before, which is no longer the newest. Nothing is
    // approved and the answer says so in code's words.
    await answer(behind, "כן");
    await expect(screen(behind).chat).toContainText(CONFIRM.not_applied);
    expect(await servicesOf()).toEqual([]);
    const refused = (await viewOf(behind, id)).turns.at(-1)!;
    expect(refused.reply!.startsWith(CONFIRM.not_applied)).toBe(true);
    await behind.close();

    // 5. The refused "כן" is itself the newest reply now, so the offer it was about is gone for every tab (a
    // yes is read against the newest reply only). The first tab, reloaded, goes on; the first suggestion has rested
    // long enough and is offered again, and the same word from this tab, which shows the newest reply, approves
    // exactly what it was shown. The stage says so, the row is the suggestion's own, the other one still waits.
    await page.reload();
    // (an offer rests for three turns after it was made: this answer asks something else, the next offers again)
    await answer(page, "עוד משהו");
    await expect(view.chat.getByText(first)).toHaveCount(1);
    await answer(page, "עוד משהו");
    await expect(view.chat.getByText(first)).toHaveCount(2);
    // the stage line is said in the screen reader's region while the turn runs and the turn's own text replaces it:
    // record what the region held (R7)
    await page.evaluate(() => {
      const heard: string[] = [];
      (window as unknown as { __heard: string[] }).__heard = heard;
      new MutationObserver(() => {
        document.querySelectorAll('[role="status"].sr-only').forEach((region) => {
          if (region.textContent) heard.push(region.textContent);
        });
      }).observe(document.body, { subtree: true, childList: true, characterData: true });
    });
    await answer(page, "כן");
    await expect(view.chat).toContainText("אושר: תספורת גברים, מחיר 70 ₪.");
    // the stage line (R7): "אישרתי את ההצעה", said once in the screen reader's region while the turn ran, and
    // never "nothing found to record" (U1) on a turn that approved something
    const heard = await page.evaluate(() =>
      (window as unknown as { __heard: string[] }).__heard.join("\n"),
    );
    expect(heard).toContain(s("chapters.stage.confirmed"));
    expect(heard).not.toContain(s("chapters.stage.nothing"));
    expect(await servicesOf()).toEqual(["תספורת גברים"]);
    const approved = (await viewOf(page, id)).turns.at(-1)!;
    expect(approved.changes).toEqual([]);
    await shot(page, "setup-v2-confirmed-he-1280");
    await page.goto(`/businesses/${id}/details?view=facts&section=services`);
    await expect(page.locator("main")).toContainText("תספורת גברים");
  });
  // T237 R4: the chapter's last answer, with a question of the owner's in the same message, gets a reply that answers and
  // asks nothing. The end card is under it with "ממשיכים" and the message box (the owner may keep typing); no "לא עכשיו",
  // no answer panel. "ממשיכים" opens the next chapter; a question of another chapter is drawn as any question.
  test("a chapter's end: the reply, the end card with the message box, then the next chapter and a question of another", async ({
    page,
  }) => {
    const id = await newSetup(page, "setupvchapter");
    await oneLeftInBusiness(page, id);
    const view = screen(page);
    const goOn = view.end.getByRole("button", { name: s("chapters.end.continue") });
    const current = page
      .getByRole("list", { name: s("chapters.barLabel") })
      .locator('[aria-current="step"]');

    await page.goto(`/businesses/${id}/setup`);
    await expect(view.chat).toContainText(hint("location.city"));
    await expect(view.end).toHaveCount(0);

    // 1. The last answer and a question in one message: stored, answered, nothing asked, no question bubble.
    await answer(page, "אנחנו בחולון, ומה שעות הפתיחה שלכם?");
    await expect(view.chat).toContainText("נרשם: העיר חולון.");
    const ended = await viewOf(page, id);
    expect(ended.turns.at(-1)).toMatchObject({ asked: null });
    expect(ended.turns.at(-1)!.reply).toBe("נרשם: העיר חולון.");
    expect(ended.turns.at(-1)!.fallback ?? null).toBeNull();
    expect(ended.open_question).toBeNull();
    await expect(view.end).toBeVisible();
    await expect(goOn).toBeVisible();
    await expect(view.composer).toBeVisible();
    await expect(page.getByRole("button", { name: s("skip") })).toHaveCount(0);
    await expect(page.getByTestId("answer-panel")).toHaveCount(0);
    // The card is above the message box, not under it (the box sticks to the bottom of the window): "ממשיכים" is
    // reachable as the page stands after the reply, at 1280 and at 375 (viewport shots: what the owner sees).
    await expectAboveComposer(page, goOn, view.composer);
    await shot(page, "setup-v2-chapter-end-he-1280", false);
    await page.setViewportSize({ width: 375, height: 812 });
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
    await expect(view.end).toBeVisible();
    await expect(view.composer).toBeInViewport();
    await expectAboveComposer(page, goOn, view.composer);
    await shot(page, "setup-v2-chapter-end-he-375", false);
    await noSidewaysScroll(page);
    await page.setViewportSize({ width: 1280, height: 720 });

    // 2. The owner keeps typing: the agent answers, the card and the message box stay; so after a reload.
    await answer(page, "שאלה אחת עוד");
    await expect(view.chat).toContainText("זה כל מה שצריך בחלק הזה.");
    await expect(view.end).toBeVisible();
    await expect(view.composer).toBeVisible();
    expect((await viewOf(page, id)).open_question).toBeNull();
    await page.reload();
    await expect(view.chat).toContainText("זה כל מה שצריך בחלק הזה.");
    await expect(view.end).toBeVisible();
    await expect(view.composer).toBeVisible();
    await expect(page.getByRole("button", { name: s("skip") })).toHaveCount(0);

    // 3. "ממשיכים": the next chapter's question, its own message box, no end card.
    await goOn.click();
    await expect(current).toContainText(s("chapters.name.services"));
    await expect(view.end).toHaveCount(0);
    await expect(view.composer).toBeVisible();
    const here = (await viewOf(page, id)).open_question!.requirement;
    expect(here.startsWith("services.") || here.startsWith("staff.")).toBe(true);
    await expect(view.chat).toContainText(hint(here));

    // 4. A message that leads to an earlier or later part: the agent asks THAT part's question. It is drawn as any
    // question (its words under the owner's), it stays the open question after a reload, and the owner's answer to it is
    // said in this chapter's chat, not folded away; the header stays on this chapter.
    await answer(page, "נחזור לחלק אחר");
    const crossed = (await viewOf(page, id)).turns.at(-1)!;
    expect(crossed.asked).not.toBeNull();
    expect(/^(services|staff)\./.test(crossed.asked!)).toBe(false);
    expect(crossed.reply).toBeTruthy();
    await expect(view.chat).toContainText(crossed.reply!);
    expect((await viewOf(page, id)).open_question?.requirement).toBe(crossed.asked);
    await expect(current).toContainText(s("chapters.name.services"));
    await page.reload();
    await expect(view.chat).toContainText(crossed.reply!);
    expect((await viewOf(page, id)).open_question?.requirement).toBe(crossed.asked);
    await expect(page.getByRole("button", { name: s("skip") })).toBeVisible();
    await shot(page, "setup-v2-cross-part-he-1280");
    await answer(page, "הנה תשובה לשאלה");
    await expect(view.chat.getByText("הנה תשובה לשאלה")).toBeVisible();
    await expect(current).toContainText(s("chapters.name.services"));
  });
});
