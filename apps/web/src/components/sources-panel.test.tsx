import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import type { SourceView } from "../sources/view";

vi.mock("../sources/actions", () => ({ readSourcesAction: vi.fn() }));

import { SourcesPanel, UploadSaid, type Message } from "./sources-panel";

const one = (over: Partial<SourceView> = {}): SourceView => ({
  id: "55555555-5555-4555-8555-555555555555",
  kind: "file",
  name: "מחירון.pdf",
  file_type: "pdf",
  size_bytes: 1000,
  status: "done",
  failure_code: null,
  pages: 2,
  characters: 800,
  pages_without_text: 0,
  suggested_count: 0,
  known_count: 0,
  dropped_count: 0,
  over_cap_count: 0,
  rejected_before_count: 0,
  address: null,
  pages_not_read: 0,
  suggested_kinds: {},
  finished_at: null,
  created_at: "2026-12-06T10:00:00Z",
  updated_at: "2026-12-06T10:01:00Z",
  ...over,
});
const draw = (locale: "he" | "en", initial: SourceView[] | null, uploads = true) =>
  html(locale, <SourcesPanel businessId={ID} initial={initial} uploads={uploads} />);
const text = (out: string) => out.replace(/<[^>]*>/g, "|").replace(/\|+/g, "|");

describe.each(["he", "en"] as const)("the uploaded documents in %s", (locale) => {
  const d = catalogues[locale].Documents;

  it("one that was read: what it found, what it did not add and why, the pages without text, the way to the suggestions", () => {
    const out = draw(locale, [
      one({
        suggested_count: 3,
        known_count: 1,
        dropped_count: 2,
        over_cap_count: 1,
        rejected_before_count: 1,
        pages_without_text: 1,
      }),
    ]);
    const plain = text(out);
    const said =
      locale === "he"
        ? [
            "3 הצעות חדשות",
            "פרט אחד כבר ידוע",
            "2 פרטים לא נוספו, כי לא מצאנו אותם במסמך כמו שהם כתובים",
            "פרט אחד לא נוסף, כי כבר ממתינות הרבה הצעות",
            "פרט אחד לא נוסף, כי כבר דחיתם אותו בעבר",
            "עמוד אחד בלי טקסט, והוא לא נקרא",
          ]
        : [
            "3 new suggestions",
            "1 detail is already known",
            "2 details were not added, because we couldn&#x27;t find them in the document as written",
            "1 detail was not added, because many suggestions are already waiting",
            "1 detail was not added, because you already rejected it before",
            "1 page has no text and was not read",
          ];
    for (const words of said) expect(plain).toContain(words);
    expect(out).toContain(`>${d.found.review}<`);
    expect(out).toContain(`href="${locale === "he" ? "" : "/en"}/businesses/${ID}/details"`);
  });

  it("one that found nothing says so and has no way to the suggestions", () => {
    const out = draw(locale, [one()]);
    expect(out).toContain(esc(d.found.nothing));
    expect(out).not.toContain(`>${d.found.review}<`);
  });

  it("queued, reading, failed and stalled each say what is going on, with a pill of its own", () => {
    const out = draw(locale, [
      one({ id: "a1111111-1111-4111-8111-111111111111", status: "queued" }),
      one({ id: "a2222222-2222-4222-8222-222222222222", status: "reading" }),
      one({
        id: "a3333333-3333-4333-8333-333333333333",
        status: "failed",
        failure_code: "model_cut_off",
      }),
      one({ id: "a4444444-4444-4444-8444-444444444444", status: "stalled" }),
    ]);
    for (const text of [
      d.status.queued,
      d.status.reading,
      d.status.failed,
      d.status.stalled,
      d.queued,
      d.reading,
      d.failure.modelCutOff,
      d.stalled,
    ]) {
      expect(out).toContain(esc(text));
    }
  });

  it("the file's name is plain text in a direction of its own, never a link or markup", () => {
    const out = draw(locale, [one({ name: "<b>x</b>‮.pdf" })]);
    expect(out).toContain("<bdi");
    expect(out).toContain("&lt;b&gt;x&lt;/b&gt;");
    expect(out).not.toContain("<b>x");
  });

  it("what an upload came to is said with the file's name in a direction of its own", () => {
    const said = (message: Message) => text(html(locale, <UploadSaid message={message} />));
    const named = (out: string) => out.includes("salon.pdf");
    expect(said({ kind: "busy", name: "salon.pdf" })).toContain("salon.pdf");
    for (const [duplicate, again] of [
      [false, false],
      [true, false],
      [true, true],
    ] as const) {
      const out = html(
        locale,
        <UploadSaid message={{ kind: "uploaded", name: "salon.pdf", duplicate, again }} />,
      );
      expect(named(out), `${duplicate} ${again}`).toBe(true);
      expect(out).toContain('<bdi class="font-medium wrap-anywhere">salon.pdf</bdi>');
    }
    expect(said({ kind: "refused", code: "file_no_text" })).toBe(d.refusal.fileNoText);
  });

  it("an owner has the upload and its hint; a viewer has the list and the reason", () => {
    const owner = draw(locale, [one()]);
    expect(owner).toContain(`>${d.upload}<`);
    expect(owner).toContain(esc(d.hint.replace("{size}", "10").replace("{pages}", "30")));
    expect(owner).toContain('accept=".pdf,.docx,.txt,.csv"');
    const viewer = draw(locale, [one()], false);
    expect(viewer).not.toContain("<input");
    expect(viewer).not.toContain(`>${d.upload}<`);
    expect(viewer).toContain(esc(d.hintReadOnly));
    expect(viewer).toContain("מחירון.pdf");
  });

  it("no documents: a calm line; a list that could not be read: that, with a retry, and not 'none'", () => {
    expect(draw(locale, [])).toContain(esc(d.empty));
    const broken = draw(locale, null);
    expect(broken).toContain(esc(d.listError));
    expect(broken).toContain(`>${d.retry}<`);
    expect(broken).not.toContain(esc(d.empty));
  });
});
