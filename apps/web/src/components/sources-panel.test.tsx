import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import type { SourceView } from "../sources/view";

vi.mock("../sources/actions", () => ({ readSourcesAction: vi.fn(), addWebsiteAction: vi.fn() }));

import type { Upload } from "../sources/upload";
import { SourcesPanel, UploadStatus } from "./sources-panel";
import { WebsiteSaid, type Message as WebsiteMessage } from "./website-form";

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
  html(
    locale,
    <SourcesPanel
      businessId={ID}
      initial={initial}
      uploads={uploads}
      timeZone="Asia/Jerusalem"
      website="www.dana.co.il"
    />,
  );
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

  const status = (upload: Upload | null, over = false) =>
    html(
      locale,
      <UploadStatus upload={upload} over={over} signInHref="/sign-in" onRetry={() => {}} />,
    );
  // In the upload's sentences the name flows with the words: a box of its own would leave the "…" alone on a line.
  const named = '<bdi class="font-medium wrap-anywhere">salon.pdf</bdi>';
  // Every live region of the block, with what it says.
  const live = (out: string) =>
    [...out.matchAll(/<(p|div) role="status"[^>]*>(.*?)<\/\1>/g)].map((found) =>
      text(found[2]!).replaceAll("|", ""),
    );
  const filled = (words: string, values: Record<string, string>) =>
    esc(
      Object.entries(values).reduce(
        (out, [key, value]) => out.replace(`{${key}}`, value),
        words.replace(/<\/?file>/g, ""),
      ),
    );

  it("uploading: the name, a bar and the percentage; a screen reader hears it four times, not a hundred", () => {
    const sending = (percent: number): Upload => ({
      phase: "sending",
      name: "salon.pdf",
      percent,
      source: null,
    });
    const out = status(sending(37));
    expect(out).toContain(named);
    expect(out).toContain('role="progressbar"');
    expect(out).toContain('aria-valuenow="37"');
    expect(out).toContain("width:37%");
    expect(out).toMatch(/<bdi dir="ltr"[^>]*>37%<\/bdi>/);
    // The two live regions: the name once, then the quarter passed. The moving percentage is in neither.
    const said = filled(d.uploading, { name: "salon.pdf" });
    expect(live(out)).toEqual([said, filled(d.progressSaid, { percent: "25" })]);
    expect(live(status(sending(49)))).toEqual(live(out));
    expect(live(status(sending(5)))).toEqual([said, ""]);
    expect(live(status(sending(75)))[1]).toBe(filled(d.progressSaid, { percent: "75" }));
    // Nothing going on: the regions are there, empty, so what comes next is heard.
    expect(live(status(null))).toEqual(["", ""]);
    expect(status(null)).not.toContain("progressbar");
  });

  it("a name longer than a line fills the line it starts on, so no end of it is left alone below", () => {
    const name = "salon_price_list_and_cancellation_policy_2027.pdf";
    const out = status({ phase: "sending", name, percent: 1, source: null });
    expect(out).toContain(`<bdi class="font-medium break-all">${name}</bdi>`);
  });

  it("uploaded: said while the reading goes on, and not after its row says how it ended", () => {
    const done: Upload = { phase: "done", name: "salon.pdf", source: one({ status: "queued" }) };
    const out = status(done);
    expect(out).toContain(named);
    expect(live(out)[0]).toBe(filled(d.uploaded, { name: "salon.pdf" }));
    expect(live(status(done, true))).toEqual(["", ""]);
  });

  it("read and refused: why and what to do stay in the card, as an alert, with the file's name", () => {
    const done: Upload = { phase: "done", name: "salon.pdf", source: one({ status: "queued" }) };
    const out = html(
      locale,
      <UploadStatus
        upload={done}
        over
        failure="refusal.fileNoText"
        signInHref="/sign-in"
        onRetry={() => {}}
      />,
    );
    const alert = /<p role="alert"[^>]*>(.*?)<\/p>/.exec(out)![1]!;
    expect(alert).toContain(named);
    expect(alert).toContain(esc(d.refusal.fileNoText));
    expect(out).not.toContain("<button");
    expect(live(out)).toEqual(["", ""]);
  });

  it("refused: why, as an alert, with nothing to try again", () => {
    const out = status({ phase: "refused", name: "salon.pdf", code: "upload_limit", source: null });
    expect(out).toMatch(/<p role="alert"[^>]*tabindex="-1"/i);
    expect(out).toContain(esc(d.refusal.uploadLimit.replace("{count}", "50")));
    expect(out).not.toContain("<button");
  });

  it.each([
    ["lost", () => d.interrupted.lost, () => d.tryUpload],
    ["failed", () => d.interrupted.failed, () => d.tryUpload],
    ["unavailable", () => d.refusal.unavailable, () => d.tryUpload],
    // Only "finished" is sent again: the button does not say the file goes up again.
    ["unstarted", () => d.interrupted.unstarted, () => d.retry],
    ["signedOut", () => d.interrupted.signedOut, () => d.retry],
  ] as const)("stopped (%s): why, as an alert, and a way to try again", (why, words, button) => {
    const out = status({ phase: "interrupted", name: "salon.pdf", why, source: null });
    const alert = /<p role="alert"[^>]*>(.*?)<\/p>/.exec(out)![1]!;
    expect(text(alert).replaceAll("|", "")).toBe(
      filled(words().replace(/<\/?link>/g, ""), { name: "salon.pdf" }),
    );
    expect(out).toContain(`>${esc(button())}</button>`);
    expect(out).not.toContain("progressbar");
    // Signed out: the way back in opens in a new tab, so the file stays with this one.
    if (why === "signedOut") expect(alert).toMatch(/<a href="\/sign-in" target="_blank"/);
  });

  it("each failure of a file's source is said in its row, with the limits filled in", () => {
    const failed = (failure_code: string) =>
      draw(locale, [one({ status: "failed", failure_code })]);
    expect(failed("duplicate")).toContain(esc(d.failure.duplicate));
    expect(failed("upload_unfinished")).toContain(esc(d.failure.uploadUnfinished));
    expect(failed("upload_missing")).toContain(esc(d.failure.uploadMissing));
    expect(failed("storage_unavailable")).toContain(esc(d.failure.storageUnavailable));
    expect(failed("file_too_large")).toContain(esc(d.refusal.fileTooLarge.replace("{size}", "10")));
    expect(draw(locale, [one({ status: "uploading" })])).toContain(esc(d.notFinished));
  });

  it("a file not yet read, or refused, has no page count to show", () => {
    const zero = locale === "he" ? "0 עמודים" : "0 pages";
    for (const status of ["uploading", "queued", "reading", "failed", "stalled"] as const) {
      const out = text(draw(locale, [one({ status, pages: 0 })], false));
      expect(out, status).not.toContain(zero);
      expect(out, status).toContain("PDF");
      expect(out, status).not.toContain(" · |");
    }
    expect(text(draw(locale, [one({ pages: 2 })]))).toContain(
      locale === "he" ? "שני עמודים" : "2 pages",
    );
  });

  it("an upload that stands still says what to do next", () => {
    const out = draw(locale, [one({ status: "uploading" })]);
    expect(out).toContain(esc(d.notFinished));
    expect(d.notFinished).toMatch(
      locale === "he" ? /אפשר להעלות את הקובץ שוב/ : /upload the file again/i,
    );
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

  // T221 item 4. In the setup's sources step the list folds (closed), so on a phone the step's own actions and the
  // chat come next instead of ~1,600 px of rows; the chat says what each reading found. The Brain's tab keeps the
  // open list with its heading.
  it("folds the list when asked: closed, named by the list's title and its count, the rows inside", () => {
    const sources = [one(), one({ id: "66666666-6666-4666-8666-666666666666", name: "b.pdf" })];
    const folded = html(
      locale,
      <SourcesPanel businessId={ID} initial={sources} uploads foldList timeZone="Asia/Jerusalem" />,
    );
    const details = /<details\b([^>]*)><summary\b[^>]*>(.*?)<\/summary>(.*?)<\/details>/s.exec(
      folded,
    );
    expect(details).not.toBeNull();
    expect(details![1]).not.toMatch(/\bopen\b/);
    const summary = text(details![2]!);
    expect(summary).toContain(esc(d.listTitle));
    expect(summary).toContain("|2|");
    expect(details![3]).toContain(`<ul aria-label="${esc(d.listLabel)}"`);
    expect(details![3]).toContain("b.pdf");
    expect(folded).not.toContain(`<h2 class="text-h3">${esc(d.listTitle)}</h2>`);
    // Unfolded by default (the Brain's tab).
    const open = draw(locale, sources);
    expect(open).not.toContain("<details");
    expect(open).toContain(`<h2 class="text-h3">${esc(d.listTitle)}</h2>`);
    // Nothing to fold: the empty state stays as it is.
    expect(
      html(
        locale,
        <SourcesPanel businessId={ID} initial={[]} uploads foldList timeZone="Asia/Jerusalem" />,
      ),
    ).not.toContain("<details");
  });
});

const site = (over: Partial<SourceView> = {}) =>
  one({
    kind: "website",
    name: "dana-salon.example",
    file_type: null,
    size_bytes: null,
    address: "https://dana-salon.example/",
    pages: 4,
    suggested_count: 5,
    suggested_kinds: { service: 3, hours: 2 },
    finished_at: new Date().toISOString(),
    ...over,
  });

describe.each(["he", "en"] as const)("websites in %s", (locale) => {
  const w = catalogues[locale].Website;
  const d = catalogues[locale].Documents;

  it("an owner has the form: a label, the address starting from the Brain's website, the button, no link", () => {
    const out = draw(locale, []);
    expect(out).toContain(esc(w.title));
    expect(out).toContain(`>${esc(w.label)}</label>`);
    expect(out).toContain('value="www.dana.co.il"');
    expect(out).toContain('dir="ltr"');
    expect(out).toContain(`>${esc(w.submit)}</button>`);
    expect(out).toContain(esc(w.hint.replace("{pages}", "20")));
  });

  it("a viewer has the list and the reason, and no form", () => {
    const out = draw(locale, [site()], false);
    expect(out).not.toContain("<form");
    expect(out).not.toContain(esc(w.submit));
    expect(out).toContain(esc(d.hintReadOnly));
    expect(out).toContain("dana-salon.example");
  });

  it("a website that was read: the host, pages, 'read today', what it found and the way to the suggestions", () => {
    const plain = text(draw(locale, [site({ pages_not_read: 3, dropped_count: 1 })]));
    for (const words of [
      "dana-salon.example",
      locale === "he" ? "אתר" : "Website",
      locale === "he" ? "4 עמודים" : "4 pages",
      w.readToday,
      locale === "he" ? "5 הצעות חדשות" : "5 new suggestions",
      locale === "he" ? "3 עמודים באתר לא נקראו" : "3 pages of the website were not read",
      locale === "he"
        ? "פרט אחד לא נוסף, כי לא מצאנו אותו בדף כמו שהוא כתוב"
        : "1 detail was not added, because we couldn&#x27;t find it on the page as written",
    ]) {
      expect(plain, words).toContain(words);
    }
    expect(draw(locale, [site()])).toContain(`>${d.found.review}<`);
  });

  it("a website read on another day says which, in the business's time zone", () => {
    const plain = text(draw(locale, [site({ finished_at: "2026-12-01T10:00:00Z" })]));
    expect(plain).not.toContain(w.readToday);
    expect(plain).toContain(locale === "he" ? "נקרא ב־1 בדצמבר 2026" : "Read on December 1, 2026");
  });

  it("a website read late in the evening in UTC is the next day in the business's time zone", () => {
    // 22:30 on 1 December in UTC is 00:30 on 2 December in Jerusalem (UTC+2): the day the owner reads is the 2nd.
    const plain = text(draw(locale, [site({ finished_at: "2026-12-01T22:30:00Z" })]));
    expect(plain).toContain(locale === "he" ? "נקרא ב־2 בדצמבר 2026" : "Read on December 2, 2026");
    expect(plain).not.toContain(locale === "he" ? "1 בדצמבר" : "December 1,");
  });

  it("the restarted and the carried-on readings are said apart, and a stuck website says it is read again", () => {
    const said = (message: WebsiteMessage) =>
      text(html(locale, <WebsiteSaid message={message} />)).replaceAll("|", "");
    const plain = (words: string) => esc(words.replace("<site>{host}</site>", "dana.co.il"));
    const base = {
      kind: "added",
      id: "x",
      host: "dana.co.il",
      duplicate: true,
      again: false,
      restarted: false,
    } as const;
    expect(said({ ...base, again: true })).toContain(plain(w.again));
    const restarted = said({ ...base, restarted: true });
    expect(restarted).toContain(plain(w.restarted));
    expect(restarted).not.toContain(plain(w.again));
  });

  it("a failed or stuck website offers 'read again' to an owner and not to a viewer; a done one never", () => {
    const rows = [
      site({
        id: "a1111111-1111-4111-8111-111111111111",
        status: "failed",
        failure_code: "timed_out",
      }),
      site({ id: "a2222222-2222-4222-8222-222222222222", status: "stalled" }),
      site({ id: "a3333333-3333-4333-8333-333333333333", status: "done" }),
      one({
        id: "a4444444-4444-4444-8444-444444444444",
        status: "failed",
        failure_code: "timed_out",
      }),
    ];
    const owner = draw(locale, rows);
    expect(owner.split(`>${esc(w.readAgain)}</button>`).length - 1).toBe(2);
    expect(draw(locale, rows, false)).not.toContain(esc(w.readAgain));
  });

  it("a website that found nothing says so in its own words", () => {
    const out = draw(locale, [site({ suggested_count: 0, suggested_kinds: {} })]);
    expect(out).toContain(esc(d.found.nothingOnSite));
    expect(out).not.toContain(`>${d.found.review}<`);
  });

  it.each([
    ["website_unreachable", "unreachable"],
    ["blocked_address", "blocked"],
    ["website_off_domain", "offDomain"],
    ["website_robots", "robots"],
    ["website_not_html", "notHtml"],
    ["website_no_text", "noText"],
    ["timed_out", "timedOut"],
    ["model_cut_off", "modelCutOff"],
  ] as const)("a website that failed with %s says why and what to do", (code, key) => {
    const out = draw(locale, [site({ status: "failed", failure_code: code, suggested_count: 0 })]);
    expect(out).toContain(esc(w.failure[key]));
    expect(out).toContain(esc(d.status.failed));
  });

  it("queued, reading and stalled are said about a website, not a document", () => {
    const out = draw(locale, [
      site({ id: "a1111111-1111-4111-8111-111111111111", status: "queued" }),
      site({ id: "a2222222-2222-4222-8222-222222222222", status: "reading" }),
      site({ id: "a4444444-4444-4444-8444-444444444444", status: "stalled" }),
    ]);
    for (const words of [w.queued, w.reading, w.stalled]) expect(out).toContain(esc(words));
    expect(out).not.toContain(esc(d.reading));
  });

  it("the host is plain text in a direction of its own, never markup or a link", () => {
    const out = draw(locale, [site({ name: "<b>x</b>.example" })]);
    expect(out).toContain("&lt;b&gt;x&lt;/b&gt;.example");
    expect(out).not.toContain("<b>x");
    expect(out).not.toContain('href="https://dana');
  });

  it("what asking came to is said with the host in a direction of its own; a refusal is its own words", () => {
    const said = (message: WebsiteMessage) => html(locale, <WebsiteSaid message={message} />);
    for (const [duplicate, again, restarted] of [
      [false, false, false],
      [true, false, false],
      [true, true, false],
      [true, false, true],
    ] as const) {
      const out = said({
        kind: "added",
        id: "55555555-5555-4555-8555-555555555555",
        host: "dana.co.il",
        duplicate,
        again,
        restarted,
      });
      expect(out).toContain(
        '<bdi class="inline-block max-w-full font-medium wrap-anywhere">dana.co.il</bdi>',
      );
    }
    const refusals = w.refusal as Record<string, string>;
    for (const reason of [
      "required",
      "addressInvalid",
      "inProgress",
      "unavailable",
      "unsure",
    ] as const) {
      expect(text(said({ kind: "refused", reason }))).toContain(text(esc(refusals[reason]!)));
    }
    expect(text(said({ kind: "refused", reason: "limit" }))).toContain("50");
  });
});
