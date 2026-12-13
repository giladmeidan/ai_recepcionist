import { expect, test, type Page } from "@playwright/test";
import { addMember, emailOf, runTag } from "./support/admin-sql";
import { callApi } from "./support/api";
import { randomPassword, signUp } from "./support/auth";
import { msg } from "./support/messages";
import { webV2Url } from "./support/ports";
import { shot } from "./support/shots";

// T233 step 8, the setup screen with the v2 turn on (project `chromium-v2`: the API there has `SETUP_AGENT_V2=1`,
// `playwright.config.ts`; the scripted model of `support/chat_api.py` answers the reply call by its prompt version).
// A no-question reply shows no open question under it and no end card; a reply names what was recorded; a refused
// reply shows the catalog's hint; a viewer has no composer. Two sign-ups in all: the owner and the viewer (the shared
// Auth rate is about 30 in five minutes).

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
const viewOf = (page: Page, id: string) =>
  callApi<View>(page, "GET", `${api(id)}/onboarding/messages`);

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

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page does not scroll sideways").toBe(0);
}

let businessId = "";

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
});
