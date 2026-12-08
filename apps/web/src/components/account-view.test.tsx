import { describe, expect, it, vi } from "vitest";
import { catalogues, esc, html } from "../test-support/businesses";
import Loading from "../app/[locale]/account/loading";
import { AccountDetails, AccountLoadError } from "./account-view";

vi.mock("next/navigation", async (original) =>
  (await import("../test-support/navigation")).withNavigation(await original()),
);

const ID = "11111111-1111-1111-1111-111111111111";

// T218: the account in a settings layout. The page tests (`account/page.test.tsx`) cover the session, the API and
// the frame; these cover what each state draws.
describe.each(["he", "en"] as const)("the account page's states in %s", (locale) => {
  const m = catalogues[locale];

  it("details: the header, then a card with its heading and the email and id as definition rows", () => {
    const out = html(locale, <AccountDetails me={{ id: ID, email: "a@example.com" }} />);
    expect(out).toMatch(new RegExp(`<h1 [^>]*>${esc(m.Account.title)}</h1>`));
    expect(out).toContain(esc(m.Account.lead));
    const card =
      /<section aria-labelledby="([^"]+)"[^>]*><div data-slot="card"[^>]*><h2 id="([^"]+)"[^>]*>([^<]*)<\/h2>(<dl.*<\/dl>)/s.exec(
        out,
      )!;
    expect(card[1]).toBe(card[2]);
    expect(card[3]).toBe(esc(m.Account.detailsTitle));
    const rows = [
      ...card[4]!.matchAll(
        /<div class="[^"]*\bborder-t\b[^"]*"><dt[^>]*>([^<]*)<\/dt><dd[^>]*>(.*?)<\/dd><\/div>/g,
      ),
    ];
    expect(rows.map((row) => row[1])).toEqual([m.Account.email, m.Account.userId]);
    // T221: whole on its own line, broken only if longer than the line.
    expect(rows[0]![2]).toBe('<bdi dir="ltr" class="[overflow-wrap:anywhere]">a@example.com</bdi>');
    expect(rows[1]![2]).toMatch(
      new RegExp(`^<bdi dir="ltr" class="[^"]*\\bfont-mono\\b[^"]*">${ID}</bdi>$`),
    );
  });

  it("no email: the no-email text in secondary text, and the id still shown", () => {
    const out = html(locale, <AccountDetails me={{ id: ID, email: null }} />);
    expect(out).toContain(`<span class="text-muted-foreground">${esc(m.Account.noEmail)}</span>`);
    expect(out).toContain(`>${ID}</bdi>`);
    expect(out).not.toContain("@");
  });

  it("error: the title, then a danger alert whose message is the live region and whose action is the retry", () => {
    const out = html(locale, <AccountLoadError locale={locale} />);
    expect(out).toMatch(new RegExp(`<h1 [^>]*>${esc(m.Account.title)}</h1>`));
    const alert = /<div data-slot="alert" data-tone="danger".*$/s.exec(out)![0];
    expect(alert).toContain(`<p role="alert">${esc(m.Account.loadError)}</p>`);
    expect(alert).toMatch(new RegExp(`<a href="[^"]*/account" [^>]*>${esc(m.Account.retry)}</a>`));
    expect(out).not.toContain("<dl");
  });

  it("loading: a hidden-from-sight status line and skeletons only", () => {
    const out = html(locale, <Loading />);
    expect(out).toContain(`<p role="status" class="sr-only">${m.Loading.label}</p>`);
    expect(out).toMatch(/^<main>/);
    expect(out).toContain('data-slot="skeleton"');
    expect(out).not.toMatch(/<(a|button|dl)\b/);
  });
});
