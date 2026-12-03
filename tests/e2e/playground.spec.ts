import { expect, test } from "@playwright/test";
import { callApi } from "./support/api";
import { ports, webUrl } from "./support/ports";
import { expectHebrewRtl } from "./support/auth";
import { en, he } from "./support/messages";
import { postFromForeignOrigin } from "./support/foreign-origin";
import {
  chat,
  lastText,
  playgroundUrl,
  publishSalon,
  RELAY,
  republish,
  say,
  startChat,
  t,
} from "./support/chat";
import { newBusiness } from "./support/details";

// T105 step 4, the playground: a chat with the receptionist, in a real browser. The API behind it runs with a
// scripted model (`support/chat_api.py`): it answers by a few words of what is asked, streams in small
// pieces, and fails once for one text, so nothing here asks a real model.

test.setTimeout(120_000);

test("playground: start, ask, see the text grow, the facts and the action line, reload, a chat on another version", async ({
  page,
}) => {
  const id = await newBusiness(page, "chat");
  const { serviceId } = await publishSalon(page, id, 120);
  const { transcript, composer, picker, newChat, announced } = chat(page);

  // From the sidebar, which has one current item, the new one.
  await page.goto(`/businesses/${id}`);
  const sidebar = page.getByRole("navigation", { name: he("Sidebar.navLabel") });
  await sidebar.getByRole("link", { name: he("Sidebar.playground") }).click();
  await expect(page).toHaveURL(playgroundUrl(id));
  await expectHebrewRtl(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(t("title"));
  await expect(sidebar.locator("[aria-current]")).toHaveText(he("Sidebar.playground"));
  // Nothing started: the empty state, the picker with the live version chosen, and no composer.
  await expect(page.getByText(t("empty"))).toBeVisible();
  await expect(composer).toHaveCount(0);
  await expect(picker.locator("option")).toHaveText([t("versionLive", { version: "1" })]);

  // Start: the chat's id is in the address, the cursor is in the composer, the greeting is there.
  const first = await startChat(page);
  await expect(page.getByText(t("chatOn", { version: "1" }))).toBeVisible();
  await expect(transcript.locator("ol > li")).toHaveCount(1);

  // Ask. The text grows in more than one step, and nothing is announced until it is complete.
  await say(page, "מה המחיר של תספורת?");
  await expect(composer).toBeFocused();
  const lengths = new Set<number>();
  let spoken = "";
  const asked = "מה המחיר של תספורת?";
  await expect
    .poll(
      async () => {
        const text = await lastText(transcript).innerText();
        if (text !== asked) lengths.add(text.length);
        const said = (await announced.allInnerTexts()).join("");
        spoken = said;
        return said;
      },
      { intervals: [30], timeout: 20_000 },
    )
    .not.toBe("");
  expect(lengths.size, "distinct lengths of the reply seen while it grew").toBeGreaterThanOrEqual(
    3,
  );
  const reply = await lastText(transcript).innerText();
  expect(spoken, "the one announcement is the whole reply").toBe(reply);
  expect(await announced.filter({ hasText: /\S/ }).count(), "regions that say something").toBe(1);

  // The facts, in words: the section and the fields, never a key or an id.
  await transcript.getByText(t("facts.summary", { count: "1" })).click();
  const entry = transcript.locator("dl");
  await expect(transcript.getByText(t("facts.sections.services"), { exact: true })).toBeVisible();
  await expect(entry).toContainText("תספורת אישה");
  await expect(entry).toContainText(t("facts.fields.price"));
  await expect(entry).toContainText(/120/);
  await expect(entry).toContainText(t("facts.minutes", { minutes: "45" }));
  await expect(page.locator("main")).not.toContainText(/services\/1|duration_minutes/);

  // A choice button sends its label, and the cursor goes back to the composer.
  await page
    .getByRole("group", { name: t("choices") })
    .getByRole("button", { name: "כן, בבקשה" })
    .click();
  await expect(transcript.getByText("כן, בבקשה", { exact: true })).toBeVisible();
  await expect(composer).toBeFocused();
  await expect(transcript.locator("ol > li")).toHaveCount(3);
  await expect(announced.filter({ hasText: /\S/ })).toHaveCount(1);

  // A message is taken: the action line is there, with its details folded, before the reply.
  await say(page, "אפשר להשאיר הודעה? אני דנה כהן, 050-123-4567");
  const line = transcript.getByText(t("actions.message_taken"));
  await expect(line).toBeVisible();
  await expect(transcript.getByText("רשמתי את ההודעה")).toBeVisible();
  await expect(transcript.getByText(t("actions.technical"))).toBeVisible();

  // A person is asked for; hair extensions are not known (and the page says so).
  await say(page, "אני רוצה לדבר עם נציג");
  await expect(transcript.getByText(t("actions.handed_off"))).toBeVisible();
  await expect(transcript.getByText("העברתי את השיחה לנציג")).toBeVisible();
  await say(page, "יש לכם תוספות שיער?");
  await expect(transcript.getByText(t("outcomeUnknown"))).toBeVisible();
  await expect(transcript.getByText("אין לי מידע על תוספות שיער")).toBeVisible();
  await expect(transcript.locator("ol > li")).toHaveCount(6);

  // A reload is the same chat, in the same order, with what it used and did.
  await page.reload();
  await expect(page).toHaveURL(new RegExp(`[?&]chat=${first}$`));
  await expect(transcript.locator("ol > li")).toHaveCount(6);
  await expect(transcript.getByText(t("facts.summary", { count: "1" }))).toBeVisible();
  await expect(transcript.getByText(t("actions.message_taken"))).toBeVisible();
  await expect(transcript.getByText(t("outcomeUnknown"))).toBeVisible();
  await expect(composer).toBeVisible();
  await expect(announced.filter({ hasText: /\S/ })).toHaveCount(0);

  // A new price, published as version 2. The old chat stays on version 1; a new one gets a choice.
  await republish(page, id, serviceId, 140);
  await page.goto(`${playgroundUrl(id)}?chat=${first}`);
  await expect(page.getByText(t("chatOn", { version: "1" }))).toBeVisible();
  await expect(picker.locator("option")).toHaveText([
    t("versionLive", { version: "2" }),
    t("versionOld", { version: "1" }),
  ]);
  await expect(picker).toHaveValue("");

  await picker.selectOption({ label: t("versionOld", { version: "1" }) });
  const second = await startChat(page);
  expect(second).not.toBe(first);
  await expect(page.getByText(t("chatOn", { version: "1" }))).toBeVisible();
  await say(page, "מה המחיר?");
  await transcript.getByText(t("facts.summary", { count: "1" })).click();
  await expect(transcript.locator("dl")).toContainText(/120/);
  await expect(transcript.locator("dl")).not.toContainText(/140/);

  await picker.selectOption({ label: t("versionLive", { version: "2" }) });
  await newChat.click();
  await expect(page.getByText(t("chatOn", { version: "2" }))).toBeVisible();
  await expect(page).not.toHaveURL(new RegExp(`${second}$`));
  await say(page, "מה המחיר?");
  await transcript.getByText(t("facts.summary", { count: "1" })).click();
  await expect(transcript.locator("dl")).toContainText(/140/);
  await expect(composer).toBeFocused();
});

test("playground: a failure says why and keeps the text, try again sends it anew, a broken stream shows the stored reply, a foreign origin is refused", async ({
  page,
}) => {
  const id = await newBusiness(page, "chatfail");
  await publishSalon(page, id);
  const { transcript, composer, announced } = chat(page);

  // The browser never holds the API token and never calls the API: every call goes to the web server.
  const requests: {
    url: string;
    method: string;
    headers: () => Promise<Record<string, string>>;
  }[] = [];
  page.on("request", (request) =>
    requests.push({
      url: request.url(),
      method: request.method(),
      headers: () => request.allHeaders(),
    }),
  );

  await page.goto(playgroundUrl(id));
  // Keyboard only: from the picker, Tab to the button, Enter; then the cursor is in the composer.
  await chat(page).picker.focus();
  await page.keyboard.press("Tab");
  await expect(chat(page).newChat).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/[?&]chat=[0-9a-f-]{36}$/);
  await expect(composer).toBeFocused();
  await page.keyboard.type("שלום");
  await page.keyboard.press("Enter");
  await expect(transcript.getByText("שלום, אני המזכירה של הסלון")).toBeVisible();
  await expect(composer).toBeFocused();

  // A failure: plain words, no code, the text is kept; "try again" sends it as a new message.
  await say(page, "תקלה בבדיקה");
  await expect(transcript.getByText(t("failure.busy"))).toBeVisible();
  await expect(composer).toHaveValue("תקלה בבדיקה");
  await expect(transcript).not.toContainText("model_overloaded");
  await expect(announced.filter({ hasText: t("failure.busy") })).toHaveCount(1);
  await transcript.getByRole("button", { name: t("tryAgain") }).click();
  await expect(transcript.getByText("שלום, אני המזכירה של הסלון")).toHaveCount(2);
  await expect(transcript.getByText("תקלה בבדיקה", { exact: true })).toHaveCount(2);
  // The failed turn is still in the transcript and has no retry any more.
  await expect(transcript.getByText(t("failure.busy"))).toBeVisible();
  await expect(transcript.getByRole("button", { name: t("tryAgain") })).toHaveCount(0);
  await expect(composer).toHaveValue("");

  // A stream that breaks before its end: the turn is stored by the API, so the page reads the chat again
  // and shows the reply once it is there. The route lets the API finish, then cuts the body before `done`.
  await page.route(RELAY, async (route) => {
    const response = await route.fetch();
    const body = await response.text();
    const cut = body.indexOf("event: done");
    const partial = cut === -1 ? body : body.slice(0, cut);
    await route.fulfill({
      status: response.status(),
      headers: { ...response.headers(), "content-length": String(Buffer.byteLength(partial)) },
      body: partial,
    });
  });
  await say(page, "מה המחיר של תספורת?");
  await expect(transcript.getByText("רוצה שאקבע?")).toBeVisible({ timeout: 20_000 });
  await expect(transcript.getByText(t("notice.lost"))).toHaveCount(0);
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toHaveCount(0);
  await expect(announced.filter({ hasText: "רוצה שאקבע?" })).toHaveCount(1);
  await page.unroute(RELAY);

  // A post from another site: refused by the web server, so nothing reaches the API; the text is kept.
  const statuses = await postFromForeignOrigin(page, RELAY);
  await say(page, "שלום מאתר אחר");
  await expect(page.getByText(t("refusal.unavailable"))).toBeVisible();
  expect(statuses).toEqual([403]);
  await expect(composer).toHaveValue("שלום מאתר אחר");
  await page.unroute(RELAY);
  await composer.press("Enter");
  await expect(transcript.getByText("שלום מאתר אחר", { exact: true })).toBeVisible();
  await expect(page.getByText(t("refusal.unavailable"))).toHaveCount(0);

  // Every call of the page went to the web server; none carried the token.
  const apiPort = String(ports.api);
  expect(requests.filter((request) => new URL(request.url).port === apiPort)).toEqual([]);
  const posts = requests.filter(
    (request) => request.method === "POST" && /\/messages$/.test(request.url),
  );
  expect(posts.length).toBeGreaterThanOrEqual(5);
  for (const post of posts) {
    const headers = await post.headers();
    expect(headers.authorization, "no Authorization header from the browser").toBeUndefined();
  }
});

test("playground: nothing published says what to do, and a chat that is not there offers a new one", async ({
  page,
}) => {
  const none = await newBusiness(page, "chatnone");
  await page.goto(playgroundUrl(none));
  await expect(page.getByText(t("neverPublished"))).toBeVisible();
  await expect(chat(page).composer).toHaveCount(0);
  await expect(chat(page).picker).toHaveCount(0);
  await page.getByRole("link", { name: t("neverPublishedLink") }).click();
  await expect(page).toHaveURL(`${webUrl}/businesses/${none}/details`);
  await expect(page.getByRole("button", { name: he("Publish.submit") })).toBeVisible();

  // Another business, published; a chat id that does not exist (or is another business's: the same).
  const id = await newBusiness(page, "chatgone");
  await publishSalon(page, id);
  const other = await callApi<{ conversation_id: string }>(
    page,
    "POST",
    `/v1/businesses/${id}/conversations`,
    {},
  );
  await page.goto(`${playgroundUrl(none)}?chat=${other.conversation_id}`);
  await expect(page.getByText(t("neverPublished"))).toBeVisible();
  await page.goto(`${playgroundUrl(id)}?chat=11111111-1111-4111-8111-111111111111`);
  await expect(page.getByText(t("chatGone"))).toBeVisible();
  await expect(chat(page).composer).toHaveCount(0);
  await chat(page).newChat.click();
  await expect(page).toHaveURL(/[?&]chat=[0-9a-f-]{36}$/);
  await expect(chat(page).composer).toBeFocused();
});

test("playground: a phone, no sideways scroll even for a long word; and the English page is left to right", async ({
  page,
}) => {
  const id = await newBusiness(page, "chatphone");
  await publishSalon(page, id);
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto(playgroundUrl(id));
  const { transcript, composer } = chat(page);
  const overflow = () =>
    page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
  expect(await overflow(), "empty page").toBe(0);
  await startChat(page);
  expect(await overflow(), "a chat with a greeting").toBe(0);
  await say(page, "מה המחיר של תספורת? " + "x".repeat(300));
  await expect(transcript.getByText("רוצה שאקבע?")).toBeVisible({ timeout: 20_000 });
  await transcript.getByText(t("facts.summary", { count: "1" })).click();
  expect(await overflow(), "a chat with a long word, a reply and its facts").toBe(0);
  await expect(composer).toBeInViewport();

  // English: left to right, the English words, and the same chat from the address.
  const chatId = new URL(page.url()).searchParams.get("chat")!;
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto(`/en/businesses/${id}/playground?chat=${chatId}`);
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(en("Playground.title"));
  await expect(page.getByLabel(en("Playground.composerLabel"))).toBeVisible();
  await expect(page.getByText(en("Playground.facts.summary", { count: "1" }))).toBeVisible();
});
