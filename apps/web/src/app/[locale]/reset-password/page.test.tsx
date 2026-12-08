// The reset-password page (T092 B4, B5, D6, D7). The real `session.ts` runs over the `@supabase/ssr`
// stub, so the recovery gate itself is under test: dropping the `amr` check turns these red.
import { AuthRetryableFetchError } from "@supabase/supabase-js";
import { createTranslator, NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../../../messages/en.json";
import he from "../../../../messages/he.json";
import { AUTH_DOWN_HEADER } from "../../../auth/auth-timeout";
import {
  fakeCookieStore,
  redirectTarget,
  resetSsr,
  ssr,
  TEST_SUPABASE_ENV,
} from "../../../auth/test-support";
import { expectAuthFrame } from "../../../test-support/auth-frame";

vi.mock("next/navigation", async (original) =>
  (await import("../../../test-support/navigation")).withNavigation(await original()),
);
vi.mock("@supabase/ssr", async () => (await import("../../../auth/test-support")).ssrModule);
const store = vi.hoisted(() => ({ current: undefined as unknown, headers: new Headers() }));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));
const catalogues = { he, en } as const;
vi.mock("next-intl/server", () => ({
  getTranslations: async ({
    locale,
    namespace,
  }: {
    locale: "he" | "en";
    namespace: "ResetPassword";
  }) => createTranslator({ locale, messages: catalogues[locale], namespace }),
}));
vi.mock("../../../auth/recovery-actions", () => ({ updatePasswordAction: vi.fn() }));

import ResetPasswordPage, { generateMetadata } from "./page";

const ago = (seconds: number) => Math.floor(Date.now() / 1000) - seconds;
const SUB = "abcdef01-1111-1111-1111-111111111111";
const claims = (amr: unknown, email: string | null = "owner@example.com") => ({
  sub: SUB,
  ...(email === null ? {} : { email }),
  amr,
});
const good = (c: object) => ({
  data: { claims: c, header: { alg: "ES256", kid: "k1" }, signature: [] },
  error: null,
});
const recovery = (age = 10) => [{ method: "recovery", timestamp: ago(age) }];

async function render(locale: string) {
  const element = await ResetPasswordPage({ params: Promise.resolve({ locale }) });
  const l = locale === "en" ? "en" : "he";
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={l} messages={catalogues[l]} timeZone="Asia/Jerusalem">
      {element}
    </NextIntlClientProvider>,
  );
}
const page = (locale: string) => ResetPasswordPage({ params: Promise.resolve({ locale }) });

beforeEach(() => {
  resetSsr();
  store.current = fakeCookieStore([{ name: "sb-127-auth-token", value: "base64-x" }]);
  store.headers = new Headers();
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  vi.spyOn(console, "error").mockImplementation(() => {});
  ssr.getClaims.mockResolvedValue(good(claims(recovery())));
  ssr.getSession.mockResolvedValue({ data: { session: { access_token: "t" } }, error: null });
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe.each([
  ["he", he, "/forgot-password?error=link"],
  ["en", en, "/en/forgot-password?error=link"],
] as const)("the reset page in %s", (locale, m, forgot) => {
  it("shows the title and the account's email from the verified claims, isolated left to right, in the sign-in frame", async () => {
    const html = await render(locale);
    expectAuthFrame(html, locale);
    expect(html).toMatch(new RegExp(`<h1[^>]*>${m.ResetPassword.title}</h1>`));
    const bdi = /<bdi[^>]*>([^<]*)<\/bdi>/.exec(html)!;
    expect(bdi[1]).toBe("owner@example.com");
    expect(bdi[0]).toContain('dir="ltr"');
    for (const cls of ["inline-block", "max-w-full", "[overflow-wrap:anywhere]"]) {
      expect(bdi[0]).toContain(cls);
    }
    const intro = /<h1[^>]*>.*?<\/h1><\/div><p[^>]*>(.*?)<\/p>/.exec(html)![1]!;
    expect(intro.replace(/<[^>]+>/g, "")).toBe(
      m.ResetPassword.forAccount.replace("<email>{email}</email>", "owner@example.com"),
    );
  });

  it("escapes an email with markup in it", async () => {
    ssr.getClaims.mockResolvedValue(good(claims(recovery(), '"><script>x</script>@e')));
    const html = await render(locale);
    expect(html).not.toContain("<script>x");
    expect(html).toContain("&lt;script&gt;x&lt;/script&gt;");
  });

  it("shows the form after the title and the account, and gives it its own locale", async () => {
    const html = await render(locale);
    expect(html).toContain(`name="locale" value="${locale}"`);
    expect(html.indexOf("</h1>")).toBeLessThan(html.indexOf("<bdi"));
    expect(html.indexOf("<bdi")).toBeLessThan(html.indexOf("<form"));
    expect(html).toContain('autoComplete="new-password"');
  });

  it("puts the verified account id in a hidden field of the form, and the email in a hidden username field", async () => {
    const html = await render(locale);
    expect(html).toContain(`type="hidden" name="account" value="${SUB}"`);
    expect(/<input[^>]*name="username"[^>]*>/.exec(html)![0]).toContain(
      'value="owner@example.com"',
    );
  });

  it("a session with no sub is the same as no session: redirect, no form", async () => {
    ssr.getClaims.mockResolvedValue(good({ ...claims(recovery()), sub: undefined }));
    expect(await redirectTarget(() => page(locale))).toBe(forgot);
  });

  it("has the title in the document title", async () => {
    expect(await generateMetadata({ params: Promise.resolve({ locale }) })).toEqual({
      title: m.ResetPassword.pageTitle,
    });
  });

  it("a recovery entry 10 s old gets the form", async () => {
    expect(await render(locale)).toContain("<form");
  });

  it.each([
    ["no session", () => ({ data: null, error: null })],
    ["amr method password", () => good(claims([{ method: "password", timestamp: ago(1) }]))],
    ["a recovery entry 3601 s old", () => good(claims(recovery(3601)))],
    ["amr missing", () => good({ sub: "u", email: "a@example.com" })],
    ["amr as a list of strings", () => good(claims(["recovery"]))],
    ["an entry with no timestamp", () => good(claims([{ method: "recovery" }]))],
    [
      "an entry whose timestamp is not a number",
      () => good(claims([{ method: "recovery", timestamp: "now" }])),
    ],
    [
      "an HS256 token with a recovery amr",
      () => ({
        ...good(claims(recovery())),
        data: { ...good(claims(recovery())).data, header: { alg: "HS256", kid: "k" } },
      }),
    ],
  ])(
    "%s: redirects to the forgot page in this locale and renders no form",
    async (_name, arrange) => {
      ssr.getClaims.mockResolvedValue(arrange());
      expect(await redirectTarget(() => page(locale))).toBe(forgot);
    },
  );

  it.each([
    ["Auth known to be down", () => store.headers.set(AUTH_DOWN_HEADER, "1")],
    ["no Supabase configuration", () => vi.stubEnv("SUPABASE_URL", "")],
    [
      "a retryable error from getClaims",
      () =>
        ssr.getClaims.mockResolvedValue({ data: null, error: new AuthRetryableFetchError("x", 0) }),
    ],
  ])(
    "%s: the sign-in frame with the title and an alert, no redirect, no form (D7)",
    async (_name, arrange) => {
      arrange();
      const html = await render(locale);
      expect(html).toMatch(new RegExp(`<h1[^>]*>${m.ResetPassword.title}</h1>`));
      // T217: the kit's danger alert, the role kept.
      expect(html).toMatch(
        new RegExp(
          `<div data-slot="alert" data-tone="danger"[^>]*role="alert"[^>]*>.*?<div>${m.AuthErrors.resetUnavailable}</div>`,
        ),
      );
      expectAuthFrame(html, locale);
      expect(html).not.toContain("<form");
      expect(html).not.toContain("<bdi");
    },
  );

  it("shows no account line when the claims carry no email, and still shows the form", async () => {
    ssr.getClaims.mockResolvedValue(good(claims(recovery(), null)));
    const html = await render(locale);
    expect(html).not.toContain("<bdi");
    expect(html).toContain("<form");
  });
});

it("has no query in its props: nothing from the URL reaches the page", () => {
  expect(ResetPasswordPage.length).toBe(1);
});

it("is a 404 for a locale that does not exist", async () => {
  await expect(page("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
  expect(await generateMetadata({ params: Promise.resolve({ locale: "xx" }) })).toEqual({});
});
