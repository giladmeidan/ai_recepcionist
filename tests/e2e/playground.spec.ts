import { expect, test, type Page } from "@playwright/test";
import { callApi } from "./support/api";
import { ports } from "./support/ports";
import { expectHebrewRtl } from "./support/auth";
import { en, he } from "./support/messages";
import { postFromForeignOrigin } from "./support/foreign-origin";
import {
  ask,
  chat,
  lastText,
  playgroundUrl,
  publishBookingSalon,
  publishSalon,
  RELAY,
  republish,
  say,
  startChat,
  t,
} from "./support/chat";
import { newBusiness } from "./support/details";
import { publishDraft } from "./support/publish";
import { shot } from "./support/shots";

// T105 step 4, the playground: a chat with the receptionist, in a real browser. The API behind it runs with a
// scripted model (`support/chat_api.py`): it answers by a few words of what is asked, streams in small
// pieces (one text slowly, for seconds), and fails once for one text, so nothing here asks a real model.
// `say` waits for the end of the turn; `ask` does not, to look at it while it runs.

test.setTimeout(150_000);

// Nothing the browser can read holds the API token: not the cookies it can see, not its storage, not the page.
async function expectNoToken(page: Page) {
  const found = await page.evaluate(() => {
    const jwt = /eyJ[\w-]{8,}\.[\w-]{8,}\./;
    const stored = [localStorage, sessionStorage].flatMap((storage) =>
      Object.keys(storage).map((key) => `${key}=${storage.getItem(key)}`),
    );
    return {
      cookie: jwt.test(document.cookie),
      storage: stored.some((entry) => jwt.test(entry)),
      html: jwt.test(document.documentElement.outerHTML),
    };
  });
  expect(found, "a token the page's own scripts can see").toEqual({
    cookie: false,
    storage: false,
    html: false,
  });
}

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
  await expect(picker.locator("option")).toHaveText([
    t("versionDraft"),
    t("versionLive", { version: "1" }),
  ]);
  // The button says which version it opens.
  await expect(newChat).toHaveText(t("newChatOn", { version: "1" }));

  // Start: the chat's id is in the address, the cursor is in the composer, the greeting is there, and the
  // page says which version the chat is on and that it is the live one.
  const first = await startChat(page);
  await expect(page.getByText(t("chatOnLive", { version: "1" }))).toBeVisible();
  await expect(transcript.locator("ol > li")).toHaveCount(1);

  // Ask. The text grows in more than one step, and nothing is announced until it is complete.
  const asked = "מה המחיר של תספורת?";
  await ask(page, asked);
  await expect(composer).toBeFocused();
  const lengths = new Set<number>();
  let spoken = "";
  await expect
    .poll(
      async () => {
        const text = await lastText(transcript).innerText();
        if (text !== asked) lengths.add(text.length);
        spoken = (await announced.allInnerTexts()).join("");
        return spoken;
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
  // The reply does not offer what the product cannot do.
  expect(reply).not.toContain("אקבע");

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
  await expect(chat(page).send).toBeVisible();
  await page
    .getByRole("group", { name: t("choices") })
    .getByRole("button", { name: "מה שעות הפעילות?" })
    .click();
  await expect(transcript.getByText("מה שעות הפעילות?", { exact: true })).toBeVisible();
  await expect(chat(page).send).toBeVisible();
  await expect(composer).toBeFocused();
  await expect(transcript.locator("ol > li")).toHaveCount(3);
  await expect(announced.filter({ hasText: /\S/ })).toHaveCount(1);

  // A message is taken: the action line is there, with its status and its details folded, before the reply,
  // and a screen reader hears what she did before what she wrote.
  await say(page, "אפשר להשאיר הודעה? אני דנה כהן, 050-123-4567");
  const line = transcript.getByText(t("actions.message_taken"));
  await expect(line).toBeVisible();
  await expect(
    transcript.getByText(t("actions.status.message_taken"), { exact: true }),
  ).toBeVisible();
  await expect(transcript.getByText("רשמתי את ההודעה")).toBeVisible();
  await expect(transcript.getByText(t("actions.technical"))).toBeVisible();
  expect((await announced.allInnerTexts()).join("")).toBe(
    `${t("actions.message_taken")}. רשמתי את ההודעה, והצוות יחזור אליכם.`,
  );

  // A person is asked for; hair extensions are not known (and the page says so).
  await say(page, "אני רוצה לדבר עם נציג");
  await expect(transcript.getByText(t("actions.handed_off"))).toBeVisible();
  await expect(transcript.getByText("העברתי את השיחה לנציג")).toBeVisible();
  await say(page, "יש לכם תוספות שיער?");
  await expect(transcript.getByText(t("outcomeUnknown"))).toBeVisible();
  await expect(transcript.getByText("אין לי מידע על תוספות שיער")).toBeVisible();
  await expect(transcript.locator("ol > li")).toHaveCount(6);
  await expectNoToken(page);

  // A reload is the same chat, in the same order, with what it used and did.
  await page.reload();
  await expect(page).toHaveURL(new RegExp(`[?&]chat=${first}$`));
  await expect(transcript.locator("ol > li")).toHaveCount(6);
  await expect(transcript.getByText(t("facts.summary", { count: "1" }))).toBeVisible();
  await expect(transcript.getByText(t("actions.message_taken"))).toBeVisible();
  await expect(transcript.getByText(t("outcomeUnknown"))).toBeVisible();
  await expect(composer).toBeVisible();
  await expect(announced.filter({ hasText: /\S/ })).toHaveCount(0);

  // A new price, published as version 2. The old chat stays on version 1 and the page says it is not the
  // live one; the picker is for the next chat, and the button names the version it opens.
  await republish(page, id, serviceId, 140);
  await page.goto(`${playgroundUrl(id)}?chat=${first}`);
  await expect(page.getByText(t("chatOnOld", { version: "1" }))).toBeVisible();
  await expect(page.getByText(t("chatOnLive", { version: "1" }))).toHaveCount(0);
  await expect(picker.locator("option")).toHaveText([
    t("versionDraft"),
    t("versionLive", { version: "2" }),
    t("versionOld", { version: "1" }),
  ]);
  await expect(picker).toHaveValue("");
  await expect(newChat).toHaveText(t("newChatOn", { version: "2" }));

  await picker.selectOption({ label: t("versionOld", { version: "1" }) });
  await expect(newChat).toHaveText(t("newChatOn", { version: "1" }));
  const second = await startChat(page);
  expect(second).not.toBe(first);
  await expect(page.getByText(t("chatOnOld", { version: "1" }))).toBeVisible();
  await say(page, "מה המחיר?");
  await transcript.getByText(t("facts.summary", { count: "1" })).click();
  await expect(transcript.locator("dl")).toContainText(/120/);
  await expect(transcript.locator("dl")).not.toContainText(/140/);

  await picker.selectOption({ label: t("versionLive", { version: "2" }) });
  await newChat.click();
  await expect(page.getByText(t("chatOnLive", { version: "2" }))).toBeVisible();
  await expect(page).not.toHaveURL(new RegExp(`${second}$`));
  await say(page, "מה המחיר?");
  // After a send the cursor is back in the composer (a click on the facts then takes it away).
  await expect(composer).toBeFocused();
  await transcript.getByText(t("facts.summary", { count: "1" })).click();
  await expect(transcript.locator("dl")).toContainText(/140/);
});

test("playground: a failure says why and keeps the text on its button, try again sends it anew, a broken stream shows the stored reply, a foreign origin is refused", async ({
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

  // A failure: plain words, no code, no word about "the model"; the composer is empty (the text is on the
  // retry button), and "try again" sends it as a new message.
  await say(page, "תקלה בבדיקה");
  await expect(transcript.getByText(t("failure.busy"))).toBeVisible();
  await expect(composer).toHaveValue("");
  await expect(transcript).not.toContainText("model_overloaded");
  await expect(announced.filter({ hasText: t("failure.busy") })).toHaveCount(1);
  await transcript.getByRole("button", { name: t("tryAgain") }).click();
  await expect(transcript.getByText("שלום, אני המזכירה של הסלון")).toHaveCount(2);
  await expect(transcript.getByText("תקלה בבדיקה", { exact: true })).toHaveCount(2);
  // The failed turn is still in the transcript and has no retry any more.
  await expect(transcript.getByText(t("failure.busy"))).toBeVisible();
  await expect(transcript.getByRole("button", { name: t("tryAgain") })).toHaveCount(0);
  await expect(composer).toHaveValue("");
  await expect(chat(page).send).toBeVisible();

  // A stream that breaks after its first piece: the turn is stored by the API, so the page reads the chat
  // again and shows the stored reply, with what only a stored turn has (its choices and its facts), and no
  // error. The route lets the API finish, then sends only what came before the first `partial` ended.
  await page.route(RELAY, async (route) => {
    const response = await route.fetch();
    const body = await response.text();
    const first = body.indexOf("event: partial");
    const cut = first === -1 ? -1 : body.indexOf("\n\n", first);
    const head = cut === -1 ? body : body.slice(0, cut + 2);
    // The body is whole now, so the length and the transfer coding of the API's answer no longer apply.
    const headers = { ...response.headers() };
    for (const name of ["content-length", "transfer-encoding", "connection", "keep-alive"]) {
      delete headers[name];
    }
    await route.fulfill({ status: response.status(), headers, body: head });
  });
  await ask(page, "מה המחיר של תספורת?");
  await expect(
    page.getByRole("group", { name: t("choices") }).getByRole("button", { name: "להשאיר הודעה" }),
  ).toBeVisible({ timeout: 30_000 });
  await expect(transcript.getByText(t("facts.summary", { count: "1" }))).toBeVisible();
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toHaveCount(0);
  await expect(page.getByRole("status").filter({ hasText: t("notice.lost") })).toHaveCount(0);
  await expect(announced.filter({ hasText: "אפשר גם להשאיר הודעה" })).toHaveCount(1);
  await expect(chat(page).send).toBeVisible();
  await page.unroute(RELAY);

  // A post from another site: refused by the web server, so nothing reaches the API; the text is kept, and
  // the notice says so.
  const statuses = await postFromForeignOrigin(page, RELAY);
  await ask(page, "שלום מאתר אחר");
  await expect(page.getByText(t("refusal.unavailable"))).toBeVisible();
  await expect(page.getByText(t("refusal.inField"))).toBeVisible();
  expect(statuses).toEqual([403]);
  await expect(composer).toHaveValue("שלום מאתר אחר");
  await page.unroute(RELAY);
  await composer.press("Enter");
  await expect(transcript.getByText("שלום מאתר אחר", { exact: true })).toBeVisible();
  await expect(page.getByText(t("refusal.unavailable"))).toHaveCount(0);
  await expect(chat(page).send).toBeVisible();

  // Every call of the page went to the web server; none carried the token, and the page cannot read it.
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
  await expectNoToken(page);
});

test("playground: a reload in the middle of a reply shows it once, two submits at once are one turn, and another tab's turn is waited for", async ({
  page,
}) => {
  const id = await newBusiness(page, "chatslow");
  await publishSalon(page, id);
  const { transcript, composer, announced, send } = chat(page);
  await page.goto(playgroundUrl(id));
  await startChat(page);
  const url = page.url();

  // Reload while the reply is still coming: the page finds the running turn, waits for it, and shows the
  // reply once, announced once, with no error and no "lost" notice.
  await ask(page, "המתנה ארוכה");
  await expect(transcript.getByText("תודה על הסבלנות")).toBeVisible({ timeout: 20_000 });
  await expect(announced.filter({ hasText: /\S/ })).toHaveCount(0);
  await page.reload();
  await expect(transcript.locator("ol > li")).toHaveCount(2);
  await expect(transcript.getByText("כדי שאפשר יהיה לרענן את הדף באמצע")).toBeVisible({
    timeout: 60_000,
  });
  await expect(transcript.getByText("תודה על הסבלנות")).toHaveCount(1);
  await expect(announced.filter({ hasText: /\S/ })).toHaveCount(1);
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toHaveCount(0);
  await expect(page.getByRole("status").filter({ hasText: t("notice.lost") })).toHaveCount(0);
  await expect(send).toBeVisible();

  // Two submits in the same moment are one message, one turn, and no refusal.
  await composer.fill("שלום פעמיים");
  await composer.evaluate((element) => {
    const form = element.closest("form")!;
    form.requestSubmit();
    form.requestSubmit();
  });
  await expect(transcript.getByText("שלום פעמיים", { exact: true })).toHaveCount(1);
  await expect(transcript.locator("ol > li")).toHaveCount(3);
  await expect(send).toBeVisible();
  await expect(transcript.locator("ol > li")).toHaveCount(3);
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toHaveCount(0);

  // Another tab of the same chat sends while a slow turn runs here: it is refused (busy), keeps its message,
  // waits for the turn that runs, and can then send it.
  const other = await page.context().newPage();
  await other.goto(url);
  const second = chat(other);
  await expect(second.transcript.locator("ol > li")).toHaveCount(3);
  await ask(page, "המתנה שוב");
  await expect(transcript.getByText("תודה על הסבלנות")).toHaveCount(2, { timeout: 20_000 });
  await ask(other, "שאלה מהלשונית השנייה");
  await expect(other.getByText(t("refusal.busy"))).toBeVisible();
  await expect(other.getByText(t("refusal.inField"))).toBeVisible();
  await expect(second.composer).toHaveValue("שאלה מהלשונית השנייה");
  await expect(second.transcript.getByText(t("waiting"))).toBeVisible();
  // Her answer to the other tab's message arrives here by itself.
  await expect(second.transcript.locator("ol > li")).toHaveCount(4, { timeout: 60_000 });
  await expect(second.transcript.getByText("כדי שאפשר יהיה לרענן את הדף באמצע")).toHaveCount(2);
  await expect(other.getByText(t("refusal.unavailable"))).toBeVisible();
  await expect(second.composer).toHaveValue("שאלה מהלשונית השנייה");
  await other.getByRole("button", { name: t("tryAgain") }).click();
  await expect(second.transcript.getByText("שאלה מהלשונית השנייה", { exact: true })).toBeVisible();
  await expect(second.transcript.locator("ol > li")).toHaveCount(5);
  await expect(second.send).toBeVisible();
  await expect(other.getByText(t("refusal.unavailable"))).toHaveCount(0);
  await other.close();
});

test("playground: nothing live offers no test chat on the publish card, and a chat that is not there offers a new one", async ({
  page,
}) => {
  const none = await newBusiness(page, "chatnone");
  await page.goto(`/businesses/${none}/publish`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Publish.title"));
  // Nothing is live, so the publish card offers no test chat (it would only lead back here).
  await expect(
    page.locator("main").getByRole("link", { name: he("Publish.action.try"), exact: true }),
  ).toHaveCount(0);

  // A second business of the same person (a new sign-up would replace the session), published; a chat id that
  // does not exist, or is another business's, reads the same.
  const { id } = await callApi<{ id: string }>(page, "POST", "/v1/businesses", {
    name: `מספרת שיחה ${Date.now()}`,
    time_zone: "Asia/Jerusalem",
    category: "hair_salon",
  });
  await publishSalon(page, id);
  const other = await callApi<{ conversation_id: string }>(
    page,
    "POST",
    `/v1/businesses/${id}/conversations`,
    {},
  );
  await page.goto(`${playgroundUrl(none)}?chat=${other.conversation_id}`);
  await expect(page.getByText(t("chatGone"))).toBeVisible();
  await expect(chat(page).composer).toHaveCount(0);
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
  await expect(transcript.getByText("אפשר גם להשאיר הודעה")).toBeVisible();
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
  await expect(page.getByText(en("Playground.chatOnLive", { version: "1" }))).toBeVisible();
});

// T301: she books and keeps a lead, in the playground, with the demo-less calendar of the e2e API (empty, in memory).
// What the page shows is the action line of what was DONE: a booking, then a lead; the words and the status pill, the
// technical details folded. The scripted model offers the first free times and calls for the summary, which code writes
// (T386); after the yes it books.
test("playground: a booking and a lead, each with its action line, he 390 and 1280, en 1280", async ({
  page,
}) => {
  const id = await newBusiness(page, "booking");
  await publishBookingSalon(page, id);
  const { transcript } = chat(page);

  await page.goto(playgroundUrl(id));
  const first = await startChat(page);
  await say(page, "היי, אפשר לקבוע תור?");
  const choices = page.getByRole("group", { name: t("choices") });
  await expect(choices.getByRole("button")).toHaveCount(3);
  // Nothing was done yet: no action line, no booking.
  await expect(transcript.getByText(t("actions.booked"))).toHaveCount(0);

  // A choice is the time; then the name and the phone; then the yes.
  const time = await choices.getByRole("button").first().innerText();
  await choices.getByRole("button").first().click();
  await expect(transcript.getByText("מה השם והטלפון")).toBeVisible();
  await say(page, "קוראים לי דנה כהן, 050-123-4567");
  await expect(transcript.getByText("פרטי התור: תספורת אישה")).toBeVisible();
  await expect(transcript.getByText(t("actions.booked"))).toHaveCount(0);
  await choices.getByRole("button", { name: "כן", exact: true }).click();
  const line = transcript.getByText(t("actions.booked"));
  await expect(line).toBeVisible();
  await expect(transcript.getByText(t("actions.status.booked"), { exact: true })).toBeVisible();
  await expect(transcript.getByText("התור נקבע")).toBeVisible();
  await transcript.getByText(t("actions.technical")).last().click();
  await expect(transcript.getByText("create_booking.v1 → booked")).toBeVisible();
  expect(time).toMatch(/\d\d\.\d\d \d\d:\d\d/);
  await expectNoToken(page);
  await shot(page, "playground-booking-he-1280");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(line).toBeVisible();
  await shot(page, "playground-booking-he-390");
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto(`/en/businesses/${id}/playground?chat=${first}`);
  await expect(page.getByText(en("Playground.actions.booked"))).toBeVisible();
  await expect(
    page.getByText(en("Playground.actions.status.booked"), { exact: true }),
  ).toBeVisible();
  await shot(page, "playground-booking-en-1280");

  // A second chat: nothing suits, so she keeps the customer's details as a lead. Never a booking.
  await page.goto(playgroundUrl(id));
  const second = await startChat(page);
  await say(page, "אין זמן שמתאים לי, אפשר שיחזרו אליי? דנה כהן, 050-123-4567");
  await expect(transcript.getByText(t("actions.lead_captured"))).toBeVisible();
  await expect(
    transcript.getByText(t("actions.status.lead_captured"), { exact: true }),
  ).toBeVisible();
  await expect(transcript.getByText(t("actions.booked"))).toHaveCount(0);
  await shot(page, "playground-lead-he-1280");
  await page.setViewportSize({ width: 390, height: 844 });
  await shot(page, "playground-lead-he-390");
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto(`/en/businesses/${id}/playground?chat=${second}`);
  await expect(page.getByText(en("Playground.actions.lead_captured"))).toBeVisible();
  await shot(page, "playground-lead-en-1280");
});

// T368: the owner tries a change on the draft before customers get it. The scripted model answers a price question with
// the price of the snapshot its chat is pinned to, so what a chat says tells which one it is on.
test.describe("playground: the draft", () => {
  // Twice the pixels, for the screenshots of the evidence.
  test.use({ deviceScaleFactor: 2 });

  const price = async (page: Page, amount: RegExp) => {
    const { transcript } = chat(page);
    await say(page, "מה המחיר?");
    await transcript
      .getByText(t("facts.summary", { count: "1" }))
      .last()
      .click();
    await expect(transcript.locator("dl").last()).toContainText(amount);
  };
  const change = (page: Page, id: string, serviceId: string, amount: number) =>
    callApi(page, "PUT", `/v1/businesses/${id}/brain/services/${serviceId}`, {
      name: "תספורת אישה",
      price_kind: "fixed",
      price_amount: amount,
      duration_minutes: 45,
    });

  test("a changed price is tried on the draft, marked as one also after a reload and a publish, with the live chat beside it", async ({
    page,
  }) => {
    const id = await newBusiness(page, "chatdraft");
    const { serviceId } = await publishSalon(page, id, 120);
    await change(page, id, serviceId, 140);
    const { transcript, picker, newChat, composer } = chat(page);
    const mark = transcript.getByText(t("chatOnDraft"), { exact: true });
    const needsNew = transcript.getByText(t("chatOnDraftHelp"));

    // The live version stays the choice; the draft is picked and opened with the keyboard.
    await page.goto(playgroundUrl(id));
    await expect(picker).toHaveValue("");
    await expect(newChat).toHaveText(t("newChatOn", { version: "1" }));
    await picker.focus();
    await picker.selectOption("draft");
    await expect(newChat).toHaveText(t("newChatOnDraft"));
    await expect(page.getByText(t("draftHelp"))).toBeVisible();
    await page.keyboard.press("Tab");
    await expect(newChat).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(composer).toBeFocused();
    const first = new URL(page.url()).searchParams.get("chat")!;
    await expect(mark).toBeVisible();
    await expect(needsNew).toBeVisible();
    await price(page, /140/);

    // A reload is the same chat, still marked, at 1280 and at 390.
    await page.reload();
    await expect(mark).toBeVisible();
    await expect(needsNew).toBeVisible();
    await expect(transcript.locator("ol > li")).toHaveCount(2);
    // The button beside "start a new chat" opens the draft, not the live version.
    await expect(picker).toHaveValue("draft");
    await expect(newChat).toHaveText(t("newChatOnDraft"));
    await transcript.getByText(t("facts.summary", { count: "1" })).click();
    // Tall windows for the pictures: the composer sticks to the bottom and would cover the facts.
    await page.setViewportSize({ width: 1280, height: 1200 });
    await shot(page, "draft-chat-he-1280");
    await page.setViewportSize({ width: 390, height: 1300 });
    await expect(mark).toBeVisible();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      ),
    ).toBe(0);
    await shot(page, "draft-chat-he-390");
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.goto(`/en/businesses/${id}/playground?chat=${first}`);
    await expect(page.getByText(en("Playground.chatOnDraft"), { exact: true })).toBeVisible();
    await expect(page.getByText(en("Playground.chatOnDraftHelp"))).toBeVisible();
    await shot(page, "draft-chat-en-1280");

    // Beside it, a live chat keeps the published price.
    const live = await page.context().newPage();
    await live.goto(playgroundUrl(id));
    await startChat(live);
    await expect(live.getByText(t("chatOnLive", { version: "1" }))).toBeVisible();
    await expect(live.getByText(t("chatOnDraft"), { exact: true })).toHaveCount(0);
    await price(live, /120/);
    await live.close();

    // Published: the old draft chat is still a draft chat, never "live".
    await publishDraft(page, id);
    await page.goto(`${playgroundUrl(id)}?chat=${first}`);
    await expect(mark).toBeVisible();
    await expect(page.getByText(t("chatOnLive", { version: "2" }))).toHaveCount(0);

    // Nothing changed since: the draft is version 2, and the page says so.
    await picker.selectOption("draft");
    await startChat(page);
    await expect(page.getByText(t("chatOnLive", { version: "2" }))).toBeVisible();
    await expect(page.getByText(t("draftSame", { version: "2" }))).toBeVisible();
    await expect(mark).toHaveCount(0);

    // A later change is in a new draft chat.
    await change(page, id, serviceId, 160);
    await picker.selectOption("draft");
    await startChat(page);
    await expect(mark).toBeVisible();
    await price(page, /160/);
  });

  test("never published: the draft is the choice, a draft that is not ready says what is missing and where, then opens", async ({
    page,
  }) => {
    const id = await newBusiness(page, "chatunpub");
    const { picker, newChat, composer } = chat(page);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(playgroundUrl(id));
    await expect(picker.locator("option")).toHaveText([t("versionDraft")]);
    await expect(picker).toHaveValue("draft");
    await expect(newChat).toHaveText(t("newChatOnDraft"));

    await newChat.click();
    const refusal = page.getByRole("alert").filter({ hasText: t("startError.draft_not_ready") });
    await expect(refusal).toContainText(he("Publish.gates.document.no_services"));
    await expect(refusal).toContainText(he("Publish.gates.document.no_weekly_hours"));
    await expect(
      refusal.getByRole("link", { name: he("Publish.gates.document.toHours") }),
    ).toBeVisible();
    await expect(composer).toHaveCount(0);
    await expect(page).not.toHaveURL(/chat=/);
    await shot(page, "draft-not-ready-he-390");

    // The link leads to where it is fixed.
    await refusal.getByRole("link", { name: he("Publish.gates.document.toServices") }).click();
    await expect(page).toHaveURL(new RegExp(`/businesses/${id}/details`));

    const base = `/v1/businesses/${id}`;
    await callApi(page, "POST", `${base}/brain/services`, {
      name: "תספורת אישה",
      price_kind: "fixed",
      price_amount: 120,
      duration_minutes: 45,
    });
    await callApi(page, "PUT", `${base}/brain/weekly-hours`, {
      days: [{ weekday: 0, is_closed: false, opens_at: "09:00", closes_at: "18:00" }],
    });
    await page.goto(playgroundUrl(id));
    await startChat(page);
    await expect(page.getByText(t("chatOnDraft"), { exact: true })).toBeVisible();
    await price(page, /120/);
  });
});
