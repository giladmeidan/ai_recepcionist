import { expect, test, type Locator, type Page } from "@playwright/test";
import { runBusinessSql, runTag } from "./support/admin-sql";
import { callApi } from "./support/api";
import { newBusiness } from "./support/details";
import { inGoogle, playGoogle, scriptGoogle, type GoogleEvent } from "./support/google";
import { en, he } from "./support/messages";
import { webUrl } from "./support/ports";
import { shot } from "./support/shots";

// T354, the switch between Google Calendar and our own diary in a real browser with the real API, against the fake Google:
// to our diary with a person for each appointment, a list that changed and an answer that was lost; back with a copy that
// failed, the page closed and opened in the middle, "stay", and the whole copy; back without Google; and, each way, a press
// that the API did and whose answer never came. What her bookings
// in Google would have left (a row and an event of the same id) is written by the test; nobody else writes there.
// Screenshots go to `E2E_SHOTS` (`E2E_SHOTS=tasks/evidence/T354 make e2e E2E_ARGS='diary-switch.spec.ts'`).

test.setTimeout(180_000);

const w = (key: string, values?: Record<string, string>) => he(`Diary.switch.${key}`, values);
const button = (scope: Page | Locator, name: string) =>
  scope.getByRole("button", { name, exact: true });
const ahead = (days: number) => new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);
// An hour of a day ahead, in UTC: whatever the clock in Israel says, it is the same instant on both sides.
const at = (days: number, clock: string) => `${ahead(days)}T${clock}:00Z`;
// A sample run's ids, in the letters an event id may have (`[a-v0-9]`).
const eventId = (name: string) => `t354${runTag()}${name}`;

async function look(page: Page, name: string, widths = [1280, 390]) {
  for (const width of widths) {
    await page.setViewportSize({ width, height: 900 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, "the page does not scroll sideways").toBe(0);
    await page.evaluate(() =>
      Promise.all(
        document
          .getAnimations()
          .filter((one) => one instanceof CSSTransition)
          .map((one) => one.finished),
      ),
    );
    await shot(page, `switch-${name}-${width}`);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

type Salon = {
  id: string;
  api: string;
  path: string;
  cut: string;
  people: Record<"dana" | "noa", string>;
};

async function connectGoogle(page: Page, id: string) {
  await playGoogle(page, "full");
  await page.goto(`/businesses/${id}/integrations`);
  await button(page.locator("[data-calendar-state]"), he("Integrations.calendar.connect")).click();
  await expect(page.locator('[data-calendar-state="connected"]')).toBeVisible();
}

// A salon with two people who work every day, connected to an empty Google.
async function salon(page: Page, user: string): Promise<Salon> {
  const id = await newBusiness(page, user);
  const api = `/v1/businesses/${id}`;
  const service = (name: string, duration_minutes: number) =>
    callApi<{ id: string }>(page, "POST", `${api}/brain/services`, { name, duration_minutes });
  const cut = (await service("תספורת אישה", 45)).id;
  const person = async (name: string) =>
    (
      await callApi<{ id: string }>(page, "POST", `${api}/diary/staff`, {
        name,
        service_ids: [cut],
        hours: [0, 1, 2, 3, 4, 5, 6].map((weekday) => ({
          weekday,
          starts_at: "08:00",
          ends_at: "20:00",
        })),
      })
    ).id;
  const people = { dana: await person("דנה"), noa: await person("נועה") };
  await scriptGoogle(page, { events: [] });
  await connectGoogle(page, id);
  return { id, api, path: `/businesses/${id}/diary/switch`, cut, people };
}

// One of her bookings in Google: the row she wrote, and the event.
function booked(one: Salon, name: string, customer: string, start: string, minutes = 45) {
  const end = new Date(Date.parse(start) + minutes * 60_000).toISOString();
  const id = eventId(name);
  runBusinessSql(
    `insert into public.bookings (business_id, booking_key, event_id, calendar_provider, service_id, service_name,
       starts_at, ends_at, customer_name, phone, simulated)
     values ('${one.id}', '${id}', '${id}', 'google', '${one.cut}', 'תספורת אישה',
       '${start}', '${end}', '${customer}', '+972500000000', false)`,
  );
  return { id, start, end, summary: `תספורת אישה · ${customer}` } satisfies GoogleEvent;
}

const appointments = async (page: Page, one: Salon) =>
  (
    await callApi<{
      appointments: {
        id: string;
        customer_name: string;
        staff_id: string;
        starts_at: string;
        status: string;
      }[];
    }>(page, "GET", `${one.api}/diary/appointments?from=${at(0, "00:00")}&to=${at(40, "00:00")}`)
  ).appointments;

const who = (page: Page, customer: string) =>
  page.getByRole("combobox", { name: new RegExp(customer) });

// The first action that `which` picks is done by the API, and its answer never reaches the page. The page's other calls
// go on, its next look at how things stand among them.
async function loseAnswer(page: Page, one: Salon, which: (body: Buffer) => boolean) {
  const lost = { count: 0 };
  await page.route(`**${one.path}`, async (route) => {
    const request = route.request();
    const body = request.postDataBuffer();
    if (request.method() !== "POST" || lost.count > 0 || body === null || !which(body)) {
      return route.continue();
    }
    lost.count += 1;
    const done = await route.fetch({ timeout: 90_000 });
    expect(done.status(), "the server did it").toBe(200);
    await route.abort();
  });
  return lost;
}

// Everything up to the press with the API's own routes, for the tests that start in our diary.
async function inOurDiary(page: Page, one: Salon) {
  const seen = await callApi<{
    seen_at: string;
    fingerprint: string;
    appointments: { id: string }[];
  }>(page, "GET", `${one.api}/diary/switch`);
  const done = await callApi<{ outcome: string }>(page, "POST", `${one.api}/diary/switch`, {
    seen_at: seen.seen_at,
    fingerprint: seen.fingerprint,
    appointments: seen.appointments.map(({ id }) => ({ id, staff_id: one.people.dana })),
    come_back: [],
    events: [],
  });
  expect(done.outcome).toBe("switched");
}

test("to our diary: a person for each appointment, a list that changed, a lost answer", async ({
  page,
}) => {
  const one = await salon(page, "switchto");
  const events: GoogleEvent[] = [
    booked(one, "a", "רותם לוי", at(3, "08:00")),
    booked(one, "b", "יעל כהן", at(3, "10:30")),
    booked(one, "c", "מיכל ברק", at(4, "14:00")),
    { id: eventId("d"), start: at(4, "07:00"), end: at(4, "08:00"), summary: "ספק מוצרים" },
    {
      id: eventId("e"),
      start: at(5, "11:00"),
      end: at(5, "12:00"),
      summary: "שיעור של נועה",
      recurrence: ["RRULE:FREQ=WEEKLY;COUNT=10"],
    },
  ];
  await scriptGoogle(page, { events });

  // From the card, which says that nothing moves without being shown first.
  await page.goto(`/businesses/${one.id}/integrations`);
  const mode = page.locator("[data-diary-mode]");
  await expect(mode).toContainText(he("Diary.mode.note"));
  await look(page, "card");
  await mode.getByRole("link", { name: he("Diary.mode.toOwn"), exact: true }).press("Enter");
  await page.waitForURL(`${webUrl}${one.path}`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(w("title.own"));
  await expect(
    page
      .getByRole("navigation")
      .getByRole("link", { name: he("Sidebar.integrations"), exact: true }),
  ).toHaveAttribute("aria-current", "page");

  const press = button(page, w("own.press"));
  await expect(page.locator('[data-row="appointments"]')).toHaveCount(3);
  await expect(page.locator('[data-row="events"]')).toHaveCount(2);
  await expect(press).toBeDisabled();
  // By keyboard.
  await who(page, "רותם לוי").focus();
  await page.keyboard.press("ArrowDown");
  await expect(who(page, "רותם לוי")).not.toHaveValue("");
  await who(page, "יעל כהן").selectOption(one.people.noa);
  await who(page, "שיעור של נועה").selectOption(one.people.noa);
  await expect(press).toBeDisabled();
  await look(page, "own");
  await page.goto(`/en${one.path}`);
  await expect(button(page, en("Diary.switch.own.press"))).toBeDisabled();
  await look(page, "own-en", [1280]);
  await page.goto(one.path);

  await who(page, "רותם לוי").selectOption(one.people.dana);
  await who(page, "יעל כהן").selectOption(one.people.noa);
  await who(page, "מיכל ברק").selectOption(one.people.dana);
  await who(page, "שיעור של נועה").selectOption(one.people.noa);

  // Meanwhile one moved and one came: nothing is written, the choices stand, and both are marked.
  await scriptGoogle(page, {
    edit: { id: eventId("b"), start: at(3, "11:30"), end: at(3, "12:15") },
  });
  const late = booked(one, "f", "שיר לביא", at(6, "09:00"));
  await scriptGoogle(page, {
    events: [
      ...events.filter((event) => event.id !== eventId("b")),
      { ...events[1]!, start: at(3, "11:30"), end: at(3, "12:15") },
      late,
    ],
  });
  await press.press("Enter");
  await expect(page.locator("[data-changed]")).toBeVisible();
  await expect(who(page, "יעל כהן")).toHaveValue(one.people.noa);
  await expect(who(page, "שיר לביא")).toHaveValue("");
  await expect(press).toBeDisabled();
  expect(await appointments(page, one)).toEqual([]);
  await look(page, "own-changed");
  await who(page, "שיר לביא").selectOption(one.people.noa);

  // The press gets no answer: the page looks again before it says anything.
  let lost = false;
  await page.route(`**${one.path}`, async (route) => {
    if (route.request().method() !== "POST" || lost) return route.continue();
    lost = true;
    await route.abort();
  });
  await press.press("Enter");
  await expect(page.locator('[data-notice="lost"]')).toHaveText(w("problems.lost.own"));
  await expect(who(page, "שיר לביא")).toHaveValue(one.people.noa);
  await page.unrouteAll({ behavior: "wait" });

  const before = await inGoogle(page);
  await press.press("Enter");
  await expect(page.locator('[data-done="own"]')).toBeVisible();
  await look(page, "own-done", [390]);
  expect(await inGoogle(page), "Google is as it was").toEqual(before);
  const moved = await appointments(page, one);
  expect(
    moved.map((row) => [row.customer_name, row.staff_id, Date.parse(row.starts_at)]).sort(),
  ).toEqual(
    [
      ["רותם לוי", one.people.dana, Date.parse(at(3, "08:00"))],
      ["יעל כהן", one.people.noa, Date.parse(at(3, "11:30"))],
      ["מיכל ברק", one.people.dana, Date.parse(at(4, "14:00"))],
      ["שיר לביא", one.people.noa, Date.parse(at(6, "09:00"))],
    ].sort(),
  );
  // Nothing about a customer or an event is in the address, now or on the way.
  expect(page.url()).toBe(`${webUrl}${one.path}`);
  await page.getByRole("link", { name: w("own.done.open"), exact: true }).press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(he("Diary.day.title"));
});

test("a list that changed is seen also when the press is on again, and a press that worked and lost its answer", async ({
  page,
}) => {
  const one = await salon(page, "switchseen");
  await scriptGoogle(page, {
    events: [
      booked(one, "a", "רותם לוי", at(3, "08:00")),
      booked(one, "b", "יעל כהן", at(3, "10:30")),
      { id: eventId("d"), start: at(4, "07:00"), end: at(4, "08:00"), summary: "ספק מוצרים" },
    ],
  });
  await page.setViewportSize({ width: 390, height: 700 });
  await page.goto(one.path);
  await who(page, "רותם לוי").selectOption(one.people.dana);
  await who(page, "יעל כהן").selectOption(one.people.noa);
  const press = button(page, w("own.press"));
  await expect(press).toBeEnabled();

  // One is deleted in Google and one moved, and neither leaves anything to choose: the press is on again at once.
  await scriptGoogle(page, { edit: { id: eventId("b"), cancelled: true } });
  await scriptGoogle(page, {
    edit: { id: eventId("d"), start: at(4, "09:00"), end: at(4, "10:00") },
  });
  await press.press("Enter");
  const said = page.locator("[data-changed]").getByRole("heading");
  await expect(said).toBeFocused();
  await expect(said).toBeInViewport();
  await expect(press).toBeEnabled();
  expect(await appointments(page, one), "nothing was written").toEqual([]);
  const gone = page.locator('[data-group="gone"]');
  await expect(gone).toContainText("יעל כהן");
  await expect(gone.getByText(w("moved"), { exact: true })).toBeVisible();
  await expect(
    page.locator('[data-row="events"]').getByText(w("moved"), { exact: true }),
  ).toBeVisible();

  // The press itself, and not the look at how things stand after it.
  const lost = await loseAnswer(page, one, (body) => body.includes("fingerprint"));
  await press.press("Enter");
  await expect(page.locator('[data-done="own"]')).toBeVisible({ timeout: 90_000 });
  expect(lost.count).toBe(1);
  await expect(page.locator("[data-notice]")).toHaveCount(0);
  // The one that did not move is named here too.
  await expect(gone).toContainText("יעל כהן");
  expect((await appointments(page, one)).map((row) => row.customer_name)).toEqual(["רותם לוי"]);
  await page.unrouteAll({ behavior: "wait" });
});

test("back to Google: the change was made and its answer was lost", async ({ page }) => {
  const one = await salon(page, "switchlost");
  await scriptGoogle(page, { events: [booked(one, "a", "רותם לוי", at(3, "08:00"))] });
  await inOurDiary(page, one);
  await callApi(page, "POST", `${one.api}/diary/appointments`, {
    request_key: crypto.randomUUID(),
    staff_id: one.people.noa,
    service_id: one.cut,
    starts_at: at(7, "09:00"),
    customer_name: "אורית כהן",
    phone: "050-0000000",
    outside_rules: true,
  });
  await page.goto(one.path);
  // Only the last call names the removals the owner was shown.
  const lost = await loseAnswer(page, one, (body) => body.includes("removals"));
  await button(page, w("back.press")).press("Enter");
  await expect(page.locator('[data-done="google"]')).toBeVisible({ timeout: 90_000 });
  expect(lost.count).toBe(1);
  await expect(page.locator("[data-notice]")).toHaveCount(0);
  const starts = (await inGoogle(page)).map((event) => Date.parse(event.start)).sort();
  expect(starts, "each once").toEqual(
    [at(3, "08:00"), at(7, "09:00")].map((iso) => Date.parse(iso)),
  );
  await page.unrouteAll({ behavior: "wait" });
  await page.reload();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(w("title.own"));
});

test("back to Google: a copy that failed, closed in the middle, stay, and then all of it", async ({
  page,
}) => {
  const one = await salon(page, "switchback");
  await scriptGoogle(page, {
    events: [
      booked(one, "a", "רותם לוי", at(3, "08:00")),
      booked(one, "b", "יעל כהן", at(3, "10:30")),
    ],
  });
  await inOurDiary(page, one);
  // Six written at the desk, one cancelled here, and one moved in Google meanwhile.
  for (const [i, customer] of ["אורית", "בתיה", "גילה", "דורית", "הדס", "ורד"].entries()) {
    await callApi(page, "POST", `${one.api}/diary/appointments`, {
      request_key: crypto.randomUUID(),
      staff_id: one.people[i % 2 === 0 ? "dana" : "noa"],
      service_id: one.cut,
      starts_at: at(7 + i, "09:00"),
      customer_name: `${customer} כהן`,
      phone: "050-0000000",
      outside_rules: true,
    });
  }
  const rotem = (await appointments(page, one)).find((row) => row.customer_name === "רותם לוי")!;
  await callApi(page, "POST", `${one.api}/diary/appointments/${rotem.id}/cancel`);
  await scriptGoogle(page, {
    edit: { id: eventId("b"), start: at(3, "12:00"), end: at(3, "12:45") },
  });

  await page.goto(`/businesses/${one.id}/integrations`);
  await page.getByRole("link", { name: he("Diary.mode.toGoogle"), exact: true }).press("Enter");
  await page.waitForURL(`${webUrl}${one.path}`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(w("title.google"));
  const copy = button(page, w("back.press"));
  await expect(page.locator('[data-group="removals"]')).toContainText("רותם לוי");
  const conflict = page.locator("[data-conflict]");
  await expect(conflict).toContainText("יעל כהן");
  await expect(copy).toBeDisabled();
  await look(page, "back");
  const ours = conflict.getByRole("radio").last();
  await ours.focus();
  await page.keyboard.press("Space");
  await expect(ours).toBeChecked();

  // Google refuses one copy each time it is tried (5 times). The others go on, slowly enough to be seen.
  await scriptGoogle(page, { fail: ["insert", "server_error", 5], slow: ["insert", 0.5] });
  await copy.press("Enter");
  await expect(page.locator("[data-copying]")).toBeVisible();
  await expect(page.getByRole("progressbar")).toBeVisible();
  await look(page, "back-copying", [390]);
  const stopped = page.locator("[data-stopped]");
  await expect(stopped.locator("[data-failed]")).toContainText("אורית כהן", { timeout: 30_000 });
  await expect(stopped.locator('[data-progress="6/7"]')).toBeVisible();
  await look(page, "back-stopped");

  // The card and the diary say that it is paused, and the page opened anew goes on from there.
  await page.goto(`/businesses/${one.id}/integrations`);
  await expect(page.locator('[data-use="copying"]')).toBeVisible();
  await expect(page.locator('[data-use="paused"]')).toBeVisible();
  await look(page, "card-paused");
  await page.goto(`/businesses/${one.id}/diary`);
  await expect(page.locator('[data-locked="paused"]')).toBeVisible();
  await expect(button(page, he("Diary.day.add"))).toHaveCount(0);
  await look(page, "diary-paused", [1280]);
  await page.getByRole("link", { name: he("Diary.day.toSwitch"), exact: true }).press("Enter");
  await expect(button(page, w("back.stopped.goOn"))).toBeVisible();

  // Stay: this attempt's copies go from Google, and the diary takes appointments again.
  await button(page, w("back.stay")).press("Enter");
  // The one whose copy was never answered may still come, so it is named.
  await expect(page.locator('[data-group="unknown"]')).toContainText("אורית כהן");
  await expect(
    page.getByRole("heading", { name: w("back.stayed.title"), exact: true }),
  ).toBeFocused();
  await look(page, "back-stayed", [390]);
  expect((await inGoogle(page)).map((event) => event.id).sort()).toEqual([
    eventId("a"),
    eventId("b"),
  ]);
  await page.goto(`/businesses/${one.id}/diary`);
  await expect(button(page, he("Diary.day.add"))).toBeVisible();

  // And the whole way: closed in the middle, then on to the end.
  await page.goto(one.path);
  await copy.press("Enter");
  await expect(page.getByRole("progressbar")).toBeVisible();
  await page.goto(`/businesses/${one.id}/integrations`);
  await page.goto(one.path);
  await button(page, w("back.stopped.goOn")).press("Enter");
  await expect(page.locator('[data-done="google"]')).toBeVisible({ timeout: 60_000 });
  const standing = await inGoogle(page);
  expect(standing).toHaveLength(7);
  expect(standing.map((event) => event.id)).not.toContain(eventId("a"));
  const yael = standing.find((event) => event.id === eventId("b"))!;
  expect(Date.parse(yael.start), "the time in our diary").toBe(Date.parse(at(3, "10:30")));

  // What was in our diary stays there to read.
  await page.getByRole("link", { name: w("back.done.open"), exact: true }).press("Enter");
  await expect(page.locator('[data-locked="before"]')).toBeVisible();
  await expect(button(page, he("Diary.day.add"))).toHaveCount(0);
  // And it is found again from the card.
  await page.goto(`/businesses/${one.id}/integrations`);
  await page.getByRole("link", { name: he("Diary.mode.readDiary"), exact: true }).press("Enter");
  await expect(page.locator('[data-locked="before"]')).toBeVisible();
});

test("back without Google after a yes of its own, and what was cancelled here stays cancelled", async ({
  page,
}) => {
  const one = await salon(page, "switchleave");
  await scriptGoogle(page, {
    events: [
      booked(one, "a", "רותם לוי", at(3, "08:00")),
      booked(one, "b", "יעל כהן", at(3, "10:30")),
    ],
  });
  await inOurDiary(page, one);
  const rotem = (await appointments(page, one)).find((row) => row.customer_name === "רותם לוי")!;
  await callApi(page, "POST", `${one.api}/diary/appointments/${rotem.id}/cancel`);
  await callApi(page, "DELETE", `${one.api}/integrations/google-calendar`);

  await page.goto(one.path);
  await expect(page.locator('[data-google="none"]')).toBeVisible();
  await look(page, "back-no-google");
  const leave = button(page, w("back.leave"));
  await leave.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText(w("back.leaveDialog.old"));
  await shot(page, "switch-back-leave-1280", false);
  await page.keyboard.press("Escape");
  await expect(leave).toBeFocused();
  await leave.press("Enter");
  await button(dialog, w("back.leaveDialog.confirm")).press("Enter");
  await expect(page.locator('[data-done="left"]')).toBeVisible();

  // To our diary again, with Google connected: the cancelled one still stands there, and it does not come back by itself.
  await connectGoogle(page, one.id);
  await page.goto(one.path);
  const cancelled = page.locator('[data-row="cancelled_here"]');
  await expect(cancelled).toContainText("רותם לוי");
  await expect(cancelled.getByRole("combobox")).toHaveValue("");
  await look(page, "own-cancelled");
  await button(page, w("own.press")).press("Enter");
  await expect(page.locator('[data-done="own"]')).toBeVisible();
  const now = await appointments(page, one);
  expect(now.find((row) => row.id === rotem.id)!.status).toBe("cancelled");
  expect(now.filter((row) => row.status === "booked")).toHaveLength(1);
});
