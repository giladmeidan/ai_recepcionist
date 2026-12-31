import { createTranslator } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FORMS, type FormName } from "../../../../../../business/details-forms";
import { redirectTarget } from "../../../../../../auth/test-support";
import { SECTIONS, type Section } from "../../../../../../business/sections";
import { BRAIN, EMPTY_BRAIN, ENTRY } from "../../../../../../test-support/brain";
import { CHANGE } from "../../../../../../test-support/proposals";
import {
  catalogues,
  esc,
  html,
  ID,
  OTHER_ID,
  view,
} from "../../../../../../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  getBusiness: vi.fn(),
  readBrain: vi.fn(),
  readLiveVersion: vi.fn(),
}));
const snapshotsApi = vi.hoisted(() => ({ readPublishView: vi.fn() }));
vi.mock("../../../../../../api/snapshots", () => snapshotsApi);
vi.mock("../../../../../../api/businesses", () => ({ getBusiness: api.getBusiness }));
vi.mock("../../../../../../api/brain", () => api);
const form = vi.hoisted(() => ({ state: { status: "idle" } as unknown }));
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useActionState: () => [form.state, "ACTION", false],
}));
vi.mock("../../../../../../business/details-actions", () => ({
  saveDetailsAction: vi.fn(),
  deleteEntryAction: vi.fn(),
}));
vi.mock("../../../../../../business/undo-action", () => ({ undoAction: vi.fn() }));
vi.mock("../../../../../../api/proposals", () => ({}));
const jar = vi.hoisted(() => ({ value: undefined as string | undefined }));
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: () => (jar.value ? { value: jar.value } : undefined) }),
}));
vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale }: { locale: "he" | "en" }) =>
    createTranslator({ locale, messages: catalogues[locale], namespace: "Details" }),
}));

import EntryPage from "./[entry]/page";
import NewEntryPage from "./new/page";
import SectionPage, { generateMetadata } from "./page";

const params = (section: string, entry = "") =>
  ({ params: Promise.resolve({ locale: "he", id: ID, section, entry }) }) as never;
const draw = async (
  page: (props: never) => Promise<React.ReactNode>,
  section: string,
  entry = "",
) => html("he", await page(params(section, entry)));
const shows = (role: string, brain = BRAIN) => {
  api.getBusiness.mockResolvedValue({ status: "ok", business: view({ role }) });
  api.readBrain.mockResolvedValue({ status: "ok", brain });
  api.readLiveVersion.mockResolvedValue({ status: "ok", live: null });
  snapshotsApi.readPublishView.mockResolvedValue({ status: "error" });
};
const notFound = expect.objectContaining({ digest: "NEXT_HTTP_ERROR_FALLBACK;404" });
// One control of the form: its tag, with what is inside it.
const control = (out: string, name: string) =>
  new RegExp(
    `<(input|select|textarea)\\b[^>]*name="${name.replace(".", "\\.")}"[^>]*>([^]*?</\\1>)?`,
  ).exec(out)?.[0] ?? "";
const he = catalogues.he;
const path = `/businesses/${ID}/details`;
// The preferences have a screen of their own (T211, `receptionist/page.test.tsx`): their section is a redirect.
const SHOWN = SECTIONS.filter(
  (section): section is Exclude<Section, "preferences"> => section !== "preferences",
);

beforeEach(() => {
  vi.clearAllMocks();
  jar.value = undefined;
  form.state = { status: "idle" };
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: "tok" });
  shows("owner");
});

describe("a section", () => {
  it("the preferences are the receptionist's settings: their old address is a redirect there", async () => {
    expect(await redirectTarget(() => draw(SectionPage, "preferences"))).toBe(
      `/businesses/${ID}/receptionist`,
    );
  });

  it.each(SHOWN)("%s: its name, the banner, the way back, its title", async (section) => {
    const out = await draw(SectionPage, section);
    expect(/<h1[^>]*>(.*?)<\/h1>/.exec(out)![1]).toBe(he.Details.sections[section].title);
    expect(out).toContain(esc(he.Details.draftNever));
    // Back to this section on the facts tab of the first page (T213).
    expect(out).toContain(`<a href="${path}?view=facts&amp;section=${section}"`);
    const title = `${he.Details.sections[section].title} – AI Business OS`;
    expect(await generateMetadata(params(section))).toEqual({ title });
  });

  it.each([
    ["contact", "contact", { city: "חולון", phone: "03-5550000", email: "" }],
    ["hours", "week", { "0.opens_at": "09:00", "1.opens_at": "" }],
  ])("%s starts with what is stored", async (section, name, values) => {
    const out = await draw(SectionPage, section);
    expect(out).toContain(`name="form" value="${name}"`);
    for (const [field, value] of Object.entries(values)) {
      expect(control(out, field)).toContain(`value="${value}"`);
    }
  });

  it("the form has every field of its table, so none is saved as empty unseen", async () => {
    const drawn: [FormName, string][] = [
      ["contact", await draw(SectionPage, "contact")],
      ["week", await draw(SectionPage, "hours")],
      ["policies", await draw(SectionPage, "policies")],
      ["services", await draw(NewEntryPage, "services")],
      ["staff", await draw(NewEntryPage, "staff")],
      ["faqs", await draw(NewEntryPage, "faqs")],
      ["dates", await draw(NewEntryPage, "hours")],
    ];
    // The preferences' and the configuration's forms are drawn by the receptionist's settings, and checked there.
    expect(drawn.map(([name]) => name).sort()).toEqual(
      Object.keys(FORMS)
        .filter((name) => name !== "preferences" && name !== "configuration")
        .sort(),
    );
    for (const [name, out] of drawn) {
      for (const field of FORMS[name].fields) expect(control(out, field), field).not.toBe("");
    }
  });

  // The keyboard comes from `inputmode`: `type="email"` and `type="url"` change what is typed.
  it.each([
    ["phone", "tel"],
    ["email", "email"],
    ["website", "url"],
  ])("contact: %s has the %s keyboard and is sent as it was typed", async (field, keyboard) => {
    const input = control(await draw(SectionPage, "contact"), field);
    expect(input).toContain(`inputMode="${keyboard}"`);
    expect(input).not.toContain("type=");
  });

  it.each([
    ["services", ENTRY.services, ["תספורת", "החל מ־", "180.50", "45 דקות"]],
    ["staff", ENTRY.staff, ["נועה", "ספרית"]],
    ["faqs", ENTRY.faqs, ["יש חניה?", "כן, ברחוב."]],
    ["hours", ENTRY.dates, ["21 באפריל 2027", "סגור", "ערב חג"]],
  ])("%s lists its entries, each a link to its page", async (section, id, texts) => {
    const out = await draw(SectionPage, section);
    const rows = [...out.matchAll(/<li class="group[^>]*><a href="([^"]*)".*?<\/a>/gs)];
    expect(rows.map((row) => row[1])).toEqual([`${path}/${section}/${id}`]);
    for (const text of texts) expect(rows[0]![0]).toContain(text);
    expect(out).toContain(`href="${path}/${section}/new"`);
  });

  it("an empty list says so, and a price that is not known is not free", async () => {
    shows("owner", EMPTY_BRAIN);
    expect(await draw(SectionPage, "staff")).toContain(he.DetailsForm.staff.empty);
    const service = { ...BRAIN.services[0]!, price_kind: null, price_amount: null };
    shows("owner", { ...BRAIN, services: [{ ...service, duration_minutes: null }] });
    const out = await draw(SectionPage, "services");
    expect(out).toContain(`>${he.DetailsForm.services.noPrice}</span>`);
  });
});

describe("an entry", () => {
  it.each([
    ["services", ENTRY.services, "תספורת"],
    ["staff", ENTRY.staff, "נועה"],
    ["faqs", ENTRY.faqs, "יש חניה?"],
    ["hours", ENTRY.dates, "21 באפריל 2027"],
  ])("%s: the entry is the title, and can be saved and deleted", async (section, id, title) => {
    const out = await draw(EntryPage, section, id.toUpperCase());
    expect(/<h1[^>]*>(.*?)<\/h1>/.exec(out)![1]).toContain(title);
    expect([...out.matchAll(new RegExp(`name="entry" value="${id}"`, "g"))]).toHaveLength(2);
    expect(/<details><summary[^>]*>([^<]*)/.exec(out)![1]).toBe(he.DetailsForm.delete.open);
    expect(out).toContain(`<a href="${path}/${section}"`);
  });

  it("a new one has no entry id and nothing to delete", async () => {
    const out = await draw(NewEntryPage, "services");
    expect(out).not.toContain('name="entry"');
    expect(out).not.toContain(he.DetailsForm.delete.open);
  });

  it.each([
    ["an unknown section", SectionPage, "nope", ""],
    ["a new entry of a section with no list", NewEntryPage, "contact", ""],
    ["an entry of a section with no list", EntryPage, "contact", ENTRY.staff],
    ["a malformed entry", EntryPage, "staff", "x"],
    ["an unknown entry", EntryPage, "staff", OTHER_ID],
    ["an entry of another list", EntryPage, "staff", ENTRY.services],
  ])("%s is not found", async (_name, page, section, entry) => {
    await expect(draw(page, section, entry)).rejects.toEqual(notFound);
  });

  it.each([
    [SectionPage, "staff", "", "staff"],
    [NewEntryPage, "staff", "", "staff/new"],
    [EntryPage, "staff", ENTRY.staff, `staff/${ENTRY.staff}`],
  ])("the Brain cannot be read: the section's name and a retry of the page", async (...args) => {
    const [page, section, entry, retry] = args;
    api.readBrain.mockResolvedValue({ status: "error" });
    const out = await draw(page, section, entry);
    expect(out).toContain(`<h1 class="text-h1">${he.Details.sections.staff.title}</h1>`);
    expect(out).toContain(`href="${path}/${retry}"`);
  });
});

// Criterion 19.
describe("who sees what", () => {
  const all = async () => [
    ...(await Promise.all(SHOWN.map((section) => draw(SectionPage, section)))),
    await draw(EntryPage, "services", ENTRY.services),
    await draw(EntryPage, "hours", ENTRY.dates),
    await draw(NewEntryPage, "services"),
  ];

  it.each(["operator", "viewer"])(
    "%s: the values, with nothing to add, save or delete",
    async (role) => {
      shows(role);
      for (const out of await all()) {
        expect(out).not.toMatch(/<(form|button|input|select|textarea|details)\b/);
        expect(out).not.toContain("/new");
        expect(out).toContain(he.Details.readOnly);
      }
      const contact = await draw(SectionPage, "contact");
      expect(contact).toContain("סוקולוב 10");
      expect(contact).toContain(he.Details.notFilled);
      const week = (await draw(SectionPage, "hours")).replace(/<[^>]*>/g, "|");
      expect(week).toMatch(/יום ראשון\|+09:00–18:00\|* · הפסקה \|*13:00–14:00/);
      expect(week).toMatch(/יום שני\|+לא מולא/);
      expect(week).toMatch(/יום שבת\|+סגור · \|*שבת/);
    },
  );

  it("administrator: everything the owner can edit", async () => {
    const owner = await all();
    shows("administrator");
    expect(await all()).toEqual(owner);
  });
});

// Criterion 12: what comes back after a refused save is in the form again, at its field.
describe("after a refused save", () => {
  const refuse = (values: object, fields: object, problem: string | null = null) => {
    form.state = { status: "refused", values, fields, problem };
  };
  const problems = he.DetailsForm.problems;

  it("a field's message is tied to it, and what was typed is there and not what is stored", async () => {
    refuse({ city: "", street: "רחוב חדש" }, { city: "required" });
    const out = await draw(SectionPage, "contact");
    const city = control(out, "city");
    expect(city).toContain('aria-invalid="true"');
    const region = /aria-describedby="([^"]*)"/.exec(city)![1]!;
    expect(out).toMatch(new RegExp(`<p [^>]*id="${region}" role="alert"`));
    expect(out).toContain(`>${problems.required}</p>`);
    expect(control(out, "street")).toContain('value="רחוב חדש"');
    expect(control(out, "phone")).toContain('value=""');
    expect(out.match(/aria-invalid="true"/g)).toHaveLength(1);
  });

  it("the choices come back: a price kind with its amount", async () => {
    refuse({ name: "x", price_kind: "fixed", price_amount: "הרבה" }, { price_amount: "amount" });
    const out = await draw(NewEntryPage, "services");
    expect(control(out, "price_kind")).toMatch(/<option value="fixed" selected="">/);
    expect(control(out, "price_amount")).toContain('value="הרבה"');
    expect(out).not.toContain("<div hidden");
    expect(out).toContain(problems.amount);
  });

  it("the choices come back: a day's state, with its hours open and its break unfolded", async () => {
    refuse(
      { "1.state": "open", "1.opens_at": "18:00", "1.break_ends_at": "09:00" },
      { "1.opens_at": "times" },
    );
    const day = /<div role="group" aria-label="יום שני".*?<\/details>/s.exec(
      await draw(SectionPage, "hours"),
    )![0];
    expect(control(day, "1.state")).toMatch(/<option value="open" selected="">/);
    expect(control(day, "1.opens_at")).toContain('value="18:00"');
    expect(day).toContain("<details open");
    expect(day).not.toContain("<div hidden");
    expect(day).toContain(problems.times);
  });

  it("an error about no field is above the button", async () => {
    refuse({ city: "x" }, {}, "unavailable");
    const out = await draw(SectionPage, "contact");
    const at = out.indexOf(problems.unavailable);
    expect(at).toBeGreaterThan(out.indexOf('name="arrival_notes"'));
    expect(at).toBeLessThan(out.indexOf("<button"));
  });
});

// T201 criterion 15. The offer over the redirect, its end and the focus are in tests/e2e.
describe("the undo of the save that was just made", () => {
  const offer = `<input type="hidden" name="change" value="${CHANGE}"/>`;

  it.each([
    ["saved", he.DetailsForm.saved],
    ["deleted", he.Undo.deleted],
  ])("an entry that was %s comes back to its list with it", async (what, text) => {
    jar.value = `${what}.${CHANGE}`;
    const out = await draw(SectionPage, "services");
    expect(out).toContain(`>${text}</p>`);
    expect(out).toContain(offer);
    expect(out).toContain('<input type="hidden" name="section" value="services"/>');
    shows("viewer");
    expect(await draw(SectionPage, "services")).not.toContain(offer);
  });

  it.each([
    [{ status: "saved", change: CHANGE }, true],
    [{ status: "saved" }, false],
  ])("a form that stays, after %j: %s", async (state, offered) => {
    form.state = state;
    const out = await draw(SectionPage, "contact");
    expect(out.includes(offer)).toBe(offered);
    // A form of its own, so a refused undo does not empty what was typed since.
    if (offered) expect(out.indexOf(offer)).toBeGreaterThan(out.indexOf("</form>"));
  });

  it("deleting no longer says that it is final", async () => {
    const out = await draw(EntryPage, "services", ENTRY.services);
    expect(out).toContain(he.DetailsForm.delete.question);
    expect(he.DetailsForm.delete.question).not.toContain("אי אפשר");
  });
});

it("after a save the form says so, in the kit's success alert (T220 U3)", async () => {
  form.state = { status: "saved" };
  expect(await draw(SectionPage, "contact")).toMatch(
    new RegExp(
      `<div role="status"[^>]*><div data-slot="alert" data-tone="success".*?<p>${he.DetailsForm.saved}</p>`,
    ),
  );
});
