import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import {
  keepDraft,
  peekDraft,
  registerDraftReader,
  START as FRESH,
  type Draft,
} from "../business/create-draft";
import { CATEGORIES } from "../business/rules";

// `useActionState` hands back a string where the real one hands back the action, so the markup shows
// what the form is wired to; `useFormStatus` says pending while `form.pending` is set.
const form = vi.hoisted(() => ({
  pending: false,
  calls: [] as unknown[][],
  state: undefined as unknown,
}));
vi.mock("react-dom", async (original) => ({
  ...(await original<typeof import("react-dom")>()),
  useFormStatus: () => ({ pending: form.pending }),
}));
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useActionState: (...args: unknown[]) => {
    form.calls.push(args);
    return [form.state ?? args[1], "CREATE-ACTION"];
  },
}));
vi.mock("../business/actions", () => ({ createBusinessAction: vi.fn() }));

import { createBusinessAction, type CreateBusinessState } from "../business/actions";
import { CreateBusinessForm } from "./create-business-form";

const catalogues = { he, en } as const;
const ZONES = ["Asia/Jerusalem", "Europe/London", "UTC"];
const START: CreateBusinessState = {
  name: "",
  timeZone: "",
  category: "",
  errors: { name: null, timeZone: null, category: null, form: null },
};
const withErrors = (
  over: Partial<CreateBusinessState["errors"]>,
  values: Partial<Omit<CreateBusinessState, "errors">> = {},
): CreateBusinessState => ({ ...START, ...values, errors: { ...START.errors, ...over } });

function render(locale: "he" | "en", state?: CreateBusinessState) {
  form.state = state;
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={catalogues[locale]} timeZone="Asia/Jerusalem">
      <CreateBusinessForm locale={locale} timeZones={ZONES} />
    </NextIntlClientProvider>,
  );
}
const esc = (text: string) => text.replaceAll("'", "&#x27;");
const tags = (html: string, name: string) =>
  [...html.matchAll(new RegExp(`<${name}\\b[^>]*>`, "g"))].map((m) => m[0]);
const attr = (tag: string, name: string) => new RegExp(`\\s${name}="([^"]*)"`).exec(tag)?.[1];
const input = (html: string, name: string) =>
  tags(html, "input").find((tag) => attr(tag, "name") === name)!;
const hintId = (html: string) => /<p data-slot="field-hint"[^>]* id="([^"]+)"/.exec(html)![1]!;
// The time zone as the form sends it while the list is closed (T361).
const hiddenZone = (html: string) =>
  tags(html, "input").find(
    (tag) => attr(tag, "name") === "time_zone" && attr(tag, "type") === "hidden",
  );
const radios = (html: string) => tags(html, "input").filter((tag) => attr(tag, "type") === "radio");
// T218: the regions are the kit's `FieldError` (its own attributes come first, and once it has text an icon
// starts it), so a region is found by its slot and its text is read without the icon.
const alerts = (html: string) =>
  [
    ...html.matchAll(/<p data-slot="field-error"[^>]* id="([^"]+)" role="alert"[^>]*>(.*?)<\/p>/g),
  ].map((m) => ({
    id: m[1]!,
    text: m[2]!.replace(/^<svg\b.*?<\/svg>/, ""),
    icon: m[2]!.startsWith('<svg aria-hidden="true"'),
  }));

beforeEach(() => {
  form.pending = false;
  form.calls.length = 0;
  form.state = undefined;
});

describe.each(["he", "en"] as const)("the create-business form in %s", (locale) => {
  const m = catalogues[locale];
  const view = (state?: CreateBusinessState) => render(locale, state);

  it("is wired to the create action, starting from an empty state", () => {
    expect(view()).toMatch(/<form[^>]*action="CREATE-ACTION"/);
    expect(form.calls[0]?.[0]).toBe(createBusinessAction);
    expect(form.calls[0]?.[1]).toEqual(START);
  });

  it("has noValidate and the hidden locale field", () => {
    const html = view();
    expect(tags(html, "form")[0]).toContain("noValidate");
    expect(input(html, "locale")).toContain('type="hidden"');
    expect(attr(input(html, "locale"), "value")).toBe(locale);
  });

  it("has a labelled name input: required, 120, dir auto, organization", () => {
    const html = view();
    const tag = input(html, "name");
    const id = attr(tag, "id")!;
    expect(html).toMatch(
      new RegExp(`<label[^>]*for="${id}"[^>]*>${esc(m.CreateBusiness.nameLabel)}</label>`),
    );
    expect(tag).toContain("required");
    expect(attr(tag, "maxLength")).toBe("120");
    expect(attr(tag, "dir")).toBe("auto");
    expect(attr(tag, "autoComplete")).toBe("organization");
    expect(attr(tag, "value")).toBe("");
  });

  // T361: almost every business is in Israel, so the list of zones is not shown until it is asked for.
  it("says Israel time under the time-zone label, with a button for another zone and no list", () => {
    const html = view();
    expect(tags(html, "select")).toEqual([]);
    expect(html).toContain(`>${esc(m.CreateBusiness.timeZoneLabel)}</p>`);
    expect(html).toContain(`>${esc(m.CreateBusiness.timeZoneIsrael)}</span>`);
    const button = new RegExp(`<button[^>]*>${esc(m.CreateBusiness.timeZoneOther)}</button>`).exec(
      html,
    )![0];
    expect(attr(button, "type")).toBe("button");
    expect(attr(hiddenZone(html)!, "value")).toBe("Asia/Jerusalem");
  });

  it("the list, when it is there, is a labelled left-to-right select of the zones, Asia/Jerusalem selected", () => {
    // Opened here by a time-zone error; the button is pressed in the browser test.
    const html = view(withErrors({ timeZone: "errorTimeZone" }));
    expect(hiddenZone(html)).toBeUndefined();
    expect(html).not.toContain(esc(m.CreateBusiness.timeZoneOther));
    const select = tags(html, "select")[0]!;
    const id = attr(select, "id")!;
    expect(html).toMatch(
      new RegExp(`<label[^>]*for="${id}"[^>]*>${esc(m.CreateBusiness.timeZoneLabel)}</label>`),
    );
    expect(attr(select, "name")).toBe("time_zone");
    expect(attr(select, "dir")).toBe("ltr");
    const options = [...html.matchAll(/<option value="([^"]*)"( selected="")?>([^<]*)<\/option>/g)];
    expect(options.map((o) => o[1])).toEqual(ZONES);
    expect(options.map((o) => o[3])).toEqual(ZONES);
    expect(options.filter((o) => o[2]).map((o) => o[1])).toEqual(["Asia/Jerusalem"]);
  });

  it("has a category fieldset with exactly the five radios, in order, none checked", () => {
    const html = view();
    const fieldset = /<fieldset[^>]*>\s*<legend[^>]*>(.*?)<\/legend>/.exec(html);
    expect(fieldset?.[1]).toBe(esc(m.CreateBusiness.categoryLabel));
    const found = radios(html);
    expect(found).toHaveLength(5);
    expect(found.map((tag) => attr(tag, "name"))).toEqual(Array(5).fill("category"));
    expect(found.map((tag) => attr(tag, "value"))).toEqual([
      "hair_salon",
      "barbershop",
      "nail_studio",
      "beauty_salon",
      "other",
    ]);
    expect(found.map((tag) => attr(tag, "value"))).toEqual(CATEGORIES);
    for (const tag of found) expect(tag).not.toContain("checked");
    // Required for assistive technology (UX-5); `noValidate` on the form keeps the browser quiet.
    for (const tag of found) expect(tag).toContain("required");
    for (const code of CATEGORIES) {
      expect(html).toMatch(
        new RegExp(
          `<label[^>]*><input[^>]*value="${code}"[^>]*/><svg[^>]*aria-hidden="true"[^>]*>.*?</svg>${esc(m.Categories[code])}</label>`,
        ),
      );
    }
  });

  it("has the submit button with the approved label", () => {
    const html = view();
    expect(html).toMatch(/<button[^>]*type="submit"/);
    expect(html).toContain(`>${esc(m.CreateBusiness.submit)}</span>`);
  });

  it("draws the focus ring on the toggle's label, because the radio is visually hidden", () => {
    const html = view();
    for (const tag of radios(html)) expect(attr(tag, "class")).toContain("sr-only");
    const label = /<label class="([^"]*)"><input[^>]*value="hair_salon"/.exec(html)![1]!;
    expect(label).toContain("has-focus-visible:outline-2");
    expect(label).toContain("has-focus-visible:outline-offset-2");
    expect(label).toContain("has-focus-visible:outline-ring");
    expect(label).toContain("has-checked:bg-accent");
  });

  // UX-1: the chosen toggle shows a check mark, so colour is not the only cue (UX-8: 13 px text).
  it("shows a check icon on the chosen toggle that follows the radio, and uses the 13 px text", () => {
    const html = view();
    for (const tag of radios(html)) expect(attr(tag, "class")).toContain("peer");
    // The toggles' icons only: the time zone's Select draws its own chevron (T216).
    const icons = [...html.matchAll(/<svg[^>]*>/g)]
      .map((m) => m[0])
      .filter((tag) => !tag.includes("pointer-events-none"));
    expect(icons).toHaveLength(5);
    for (const icon of icons) {
      expect(icon).toContain('aria-hidden="true"');
      // The icon keeps its space on every toggle (a choice must not change any toggle's width, or
      // the row re-wraps on a phone): invisible unless chosen, never `hidden` or `display: none`.
      const classes = (attr(icon, "class") ?? "").split(" ");
      expect(classes).toContain("invisible");
      expect(classes).toContain("peer-checked:visible");
      expect(classes).not.toContain("hidden");
      expect(classes).not.toContain("peer-checked:block");
      expect(classes).not.toContain("peer-checked:hidden");
    }
    const label = /<label class="([^"]*)"><input[^>]*value="hair_salon"/.exec(html)![1]!;
    expect(label).toContain("text-small");
    expect(label).not.toMatch(/\btext-sm\b/);
    expect(html).toMatch(/<legend class="[^"]*\bmb-2\b/);
  });

  // T218 review (UX #5, code #3): 44 px; a choice changes no weight (so no width), and the check sits in the start
  // padding, which equals the end padding, so an unchosen toggle is not off-centre.
  it("toggles are 44 px, change no weight when chosen and hold the check in equal padding", () => {
    const label = /<label class="([^"]*)"><input[^>]*value="hair_salon"/
      .exec(view())![1]!
      .split(" ");
    expect(label).toEqual(expect.arrayContaining(["h-11", "px-7", "relative"]));
    expect(label.filter((c) => /font-(medium|semibold)/.test(c))).toEqual([]);
    expect(label.filter((c) => /^(ps|pe)-/.test(c))).toEqual([]);
    const icon = /<label[^>]*><input[^>]*value="hair_salon"[^>]*\/><svg[^>]*class="([^"]*)"/.exec(
      view(),
    )![1]!;
    expect(icon.split(" ")).toEqual(expect.arrayContaining(["absolute", "start-2"]));
  });

  // UX-6: the zone keeps `dir="ltr"` but is aligned to the start of a right-to-left page.
  it("aligns the select's text to the page start in Hebrew while it stays dir=ltr", () => {
    const select = tags(view(withErrors({}, { timeZone: "UTC" })), "select")[0]!;
    expect(attr(select, "dir")).toBe("ltr");
    expect(attr(select, "class")).toContain("rtl:text-end");
  });

  // QA-5: `useFormStatus` is mocked here, so this is the check that the fields, the alert regions and
  // the button really are inside the `<form>`: only there does the real hook see the pending state.
  it("holds every field, every alert region and the submit button inside the form", () => {
    const html = view();
    const inside = html.slice(html.indexOf("<form"), html.indexOf("</form>"));
    for (const needle of [
      'name="name"',
      'name="time_zone"',
      'name="locale"',
      'type="submit"',
      'role="status"',
    ]) {
      expect(inside, needle).toContain(needle);
    }
    expect(inside.match(/name="category"/g)).toHaveLength(5);
    expect(inside.match(/role="alert"/g)).toHaveLength(4);
    expect(html.indexOf("</form>")).toBeGreaterThan(html.indexOf('type="submit"'));
  });

  it("has an empty alert region under every field and above the button on a fresh form", () => {
    const html = view();
    const found = alerts(html);
    expect(found).toHaveLength(4);
    for (const region of found) expect(region.text).toBe("");
    expect(html).not.toMatch(/\saria-invalid=/);
    // T218: the one description on a fresh form is the name's hint.
    const described = [...html.matchAll(/\saria-describedby="([^"]*)"/g)].map((d) => d[1]);
    expect(described).toEqual([hintId(html)]);
    expect(attr(input(html, "name"), "aria-describedby")).toBe(hintId(html));
  });

  it("shows the values of the state again: name, zone and category", () => {
    const html = view(
      withErrors(
        { form: "errorGeneric" },
        { name: "סלון Dana", timeZone: "Europe/London", category: "nail_studio" },
      ),
    );
    expect(attr(input(html, "name"), "value")).toBe("סלון Dana");
    expect(html).toContain('<option value="Europe/London" selected="">');
    expect(html).not.toContain('<option value="Asia/Jerusalem" selected="">');
    expect(
      radios(html)
        .filter((tag) => tag.includes("checked"))
        .map((tag) => attr(tag, "value")),
    ).toEqual(["nail_studio"]);
  });

  it("a name error: the message in the name's region, the input invalid and described by it", () => {
    const html = view(withErrors({ name: "errorNameRequired" }));
    const [nameRegion] = alerts(html);
    expect(nameRegion!.text).toBe(esc(m.CreateBusiness.errorNameRequired));
    const tag = input(html, "name");
    expect(attr(tag, "aria-invalid")).toBe("true");
    // T218: the hint first, then the error.
    expect(attr(tag, "aria-describedby")).toBe(`${hintId(html)} ${nameRegion!.id}`);
    expect(html).not.toContain(esc(m.CreateBusiness.errorTimeZone));
  });

  // T218: the kit's look: an icon at the start of a message, so it is not told by colour alone.
  it("a message starts with a hidden icon, and an empty region has none", () => {
    const found = alerts(view(withErrors({ name: "errorName" })));
    expect(found.map((region) => region.icon)).toEqual([true, false, false, false]);
  });

  it("has the hint under the name, before its error region", () => {
    const html = view();
    const hint = html.indexOf(`>${esc(m.CreateBusiness.nameHint)}</p>`);
    expect(hint).toBeGreaterThan(html.indexOf('name="name"'));
    expect(hint).toBeLessThan(html.indexOf(alerts(html)[0]!.id));
  });

  it("the name message takes {max} as 120", () => {
    const html = view(withErrors({ name: "errorName" }));
    expect(alerts(html)[0]!.text).toBe(esc(m.CreateBusiness.errorName.replace("{max}", "120")));
    expect(html).not.toContain("{max}");
  });

  it("a time-zone error: on the select, not on the name", () => {
    const html = view(withErrors({ timeZone: "errorTimeZone" }));
    const [, zoneRegion] = alerts(html);
    expect(zoneRegion!.text).toBe(esc(m.CreateBusiness.errorTimeZone));
    const select = tags(html, "select")[0]!;
    expect(attr(select, "aria-invalid")).toBe("true");
    expect(attr(select, "aria-describedby")).toBe(zoneRegion!.id);
    expect(attr(input(html, "name"), "aria-invalid")).toBeUndefined();
  });

  it("a category error: the fieldset is described by it and the radios are invalid", () => {
    const html = view(withErrors({ category: "errorCategory" }));
    const [, , categoryRegion] = alerts(html);
    expect(categoryRegion!.text).toBe(esc(m.CreateBusiness.errorCategory));
    expect(tags(html, "fieldset")[0]).toContain(`aria-describedby="${categoryRegion!.id}"`);
    for (const tag of radios(html)) {
      expect(attr(tag, "aria-invalid")).toBe("true");
      // UX-4: each radio is described by the message too.
      expect(attr(tag, "aria-describedby")).toBe(categoryRegion!.id);
    }
    expect(attr(input(html, "name"), "aria-invalid")).toBeUndefined();
  });

  it.each([
    ["errorUnavailable", m.CreateBusiness.errorUnavailable],
    ["errorLimit", m.CreateBusiness.errorLimit],
    ["errorGeneric", m.CreateBusiness.errorGeneric],
  ] as const)(
    "a form error (%s): the message just above the button, no field invalid",
    (key, text) => {
      const html = view(withErrors({ form: key }));
      const found = alerts(html);
      expect(found[3]!.text).toBe(esc(text));
      expect(found.slice(0, 3).map((region) => region.text)).toEqual(["", "", ""]);
      expect(html).not.toMatch(/\saria-invalid=/);
      expect(html.indexOf(found[3]!.id)).toBeLessThan(html.indexOf('type="submit"'));
    },
  );

  it("all three errors at once: each in its own region", () => {
    const html = view(
      withErrors({ name: "errorName", timeZone: "errorTimeZone", category: "errorCategory" }),
    );
    expect(alerts(html).map((region) => region.text)).toEqual([
      esc(m.CreateBusiness.errorName.replace("{max}", "120")),
      esc(m.CreateBusiness.errorTimeZone),
      esc(m.CreateBusiness.errorCategory),
      "",
    ]);
  });

  // B7: pending.
  it("pending: the button for another zone is disabled", () => {
    form.pending = true;
    expect(view()).toMatch(
      new RegExp(`<button[^>]*\\sdisabled=""[^>]*>${esc(m.CreateBusiness.timeZoneOther)}</button>`),
    );
  });

  it("pending: the button, the name, the select and the five radios are disabled, and the status line says so", () => {
    form.pending = true;
    const html = view(withErrors({}, { timeZone: "Europe/London" }));
    expect(html).toMatch(/<button[^>]*\sdisabled=""/);
    expect(attr(input(html, "name"), "disabled")).toBe("");
    expect(tags(html, "select")[0]).toContain('disabled=""');
    for (const tag of radios(html)) expect(tag).toContain('disabled=""');
    expect(html).toMatch(
      new RegExp(`<p role="status" class="sr-only">${esc(m.CreateBusiness.pending)}</p>`),
    );
    expect(html).toMatch(
      new RegExp(`<span class="col-start-1 row-start-1">${esc(m.CreateBusiness.pending)}</span>`),
    );
  });

  it("not pending: nothing disabled and an empty status line", () => {
    const html = view();
    expect(html).not.toMatch(/<(button|input|select)[^>]*\sdisabled=""/);
    expect(html).toMatch(/<p role="status" class="sr-only"><\/p>/);
  });
});

// After the language switch the form starts from the draft the old form left (T075). The draft is
// read while rendering and only an effect clears it, so React rendering twice shows it twice.
describe("the create-business form after the language switch", () => {
  // The old form registers its reader and the switch is pressed; unregistering ends each test.
  const unregister: (() => void)[] = [];
  afterEach(() => {
    while (unregister.length) unregister.pop()!();
  });
  const left = (draft: Draft) => {
    unregister.push(registerDraftReader(() => draft));
    keepDraft();
  };

  it("shows the name, the zone and the category it was left with", () => {
    left({ name: "Noa", timeZone: "Europe/London", category: "barbershop" });
    const html = render("en");
    expect(attr(input(html, "name"), "value")).toBe("Noa");
    const options = [...html.matchAll(/<option value="([^"]*)"( selected="")?>/g)];
    expect(options.filter((o) => o[2]).map((o) => o[1])).toEqual(["Europe/London"]);
    expect(
      radios(html)
        .filter((tag) => tag.includes("checked"))
        .map((tag) => attr(tag, "value")),
    ).toEqual(["barbershop"]);
    expect(alerts(html).map((alert) => alert.text)).toEqual(["", "", "", ""]);
  });

  it("a partial draft keeps the rest at its normal start", () => {
    left({ name: "", timeZone: "", category: "other" });
    const html = render("he");
    expect(attr(input(html, "name"), "value")).toBe("");
    expect(tags(html, "select")).toEqual([]);
    expect(attr(hiddenZone(html)!, "value")).toBe("Asia/Jerusalem");
    expect(
      radios(html)
        .filter((tag) => tag.includes("checked"))
        .map((tag) => attr(tag, "value")),
    ).toEqual(["other"]);
  });

  it("an unknown zone or category gives the field's normal start", () => {
    left({ name: "Noa", timeZone: "Mars/Base", category: "__proto__" });
    const html = render("en");
    expect(tags(html, "select")).toEqual([]);
    expect(attr(hiddenZone(html)!, "value")).toBe("Asia/Jerusalem");
    expect(radios(html).filter((tag) => tag.includes("checked"))).toEqual([]);
  });

  it("rendering twice shows the draft both times: render never clears it", () => {
    left({ name: "Noa", timeZone: "UTC", category: "other" });
    const first = render("en");
    const second = render("en");
    expect(second).toBe(first);
    expect(attr(input(second, "name"), "value")).toBe("Noa");
    expect(peekDraft()).not.toBeNull();
  });

  it("with no draft the first state is the fresh form's, with the markup it has today", () => {
    const html = render("en");
    expect(form.calls[0]?.[1]).toBe(FRESH);
    expect(render("en", { ...FRESH, errors: { ...FRESH.errors } })).toBe(html);
  });

  it("nothing typed is the fresh form", () => {
    const fresh = render("en");
    left({ name: "", timeZone: "", category: "" });
    expect(render("en")).toBe(fresh);
  });
});
