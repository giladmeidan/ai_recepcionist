---
id: T015
title: Web edge cases
group: phase-0
track:
tags: ui
depends: T004
touches:
status: done
lane:
branch: task/T015-web-edge-cases
pr: 14
done: 2026-11-28
waits:
spend:
---
# T015 — Web edge cases: malformed URLs, 404 on proxy-skipped paths, locale switch keeps the query, vitest timeZone warning

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `ui` |
| Depends on | T004 |
| Branch | `task/T015-web-edge-cases` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal
Four rough edges the T004 review and verification found in `apps/web` are gone. A garbled URL
such as `/%ZZ` now gets the localized not-found page, not a 500. A path the proxy skips, such as
`/robots.txt`, gets the same server-rendered Hebrew RTL not-found page as any other unknown URL,
not Next's empty `__next_error__` shell. The language switch keeps the query string. The web unit
tests run without next-intl's `ENVIRONMENT_FALLBACK` stack trace.

This hardens the Hebrew RTL shell behind the Phase 0 exit criterion ("the owner … sees the
dashboard in Hebrew, right-to-left"). It also leaves T007 a predictable proxy: T007 adds the
session refresh there.

### What the planner found (reproduced on this branch, Next 16.4.6, next-intl 4.16.2)

Run on 2026-11-28 with `next dev -H 127.0.0.1` and with `next build && next start -H 127.0.0.1`.
The probe script printed status, the `<html>` tag and the `h1`.

| Path | `next start` today | `next dev` today |
|---|---|---|
| `/%ZZ`, `/a%ZZ`, `/%E0%A4%A`, `/%`, `/en%ZZ`, `/api%ZZ`, `/%ZZ.txt` | **500**, plain text `Internal Server Error` | 400, Next's English pages-router `_error` page ("400 Bad Request"), no `lang` or `dir` |
| `/en/%ZZ` | 404, but **Hebrew** (`lang="he" dir="rtl"`) | same |
| `/he/%ZZ`, `/x/%ZZ`, `/api/%ZZ`, `/_next/%ZZ` | 404 Hebrew global-not-found (fine) | same |
| `/robots.txt`, `/foo.txt`, `/x.png` | 404, **`<html id="__next_error__">`**, no text | same |
| `/en/x.json` | 404 global-not-found, but **Hebrew** | same |
| `/api/x`, `/trpc/a`, `/_vercel/x` | 404 Hebrew global-not-found (fine) | same |

**Root cause, item 1 (`/%ZZ`).** In `next-intl/dist/esm/development/middleware/middleware.js`
(lines 13–20), the middleware runs `decodeURI` on the path. When that throws, it returns
`NextResponse.next()` without setting the `x-next-intl-locale` header, so that Next will answer
400. Next then fails to decode the `[locale]` dynamic segment
(`next/dist/server/lib/router-utils/decode-path-params.js:32` throws `DecodeError`).
`next/dist/server/lib/router-server.js` (about lines 635–660) catches it and tries to render
`/400` through the pages-router `_error`. In dev that page renders (English, no `dir`). In
`next start` the `_error` render fails in this App-Router-only build, and the code falls back to
a plain-text 500. The last step is a hypothesis that fits what we saw; it was not traced line by
line.

`/en/%ZZ` does not decode a dynamic param, because `en` is the param and `%ZZ` is an unmatched
tail. So it reaches global-not-found, but next-intl never set the locale header, and the page
falls back to Hebrew. `/%ZZ.txt` is skipped by the matcher, so the proxy never runs on it. Next
still decodes `[locale]` and fails. **A proxy-only fix therefore leaves `/%ZZ.txt` at 500.**

**Root cause, item 2 (empty 404).** A single-segment path the proxy skips (`/robots.txt`) is not
"unmatched": it matches `app/[locale]/(shell)/page.tsx` with `locale = "robots.txt"`. The
layout's `hasLocale` check then calls `notFound()`. A thrown `notFound()` in Next 16.4.6 gives
the empty `__next_error__` shell (documented in `apps/web/README.md`). Multi-segment skipped
paths (`/en/x.json`) are unmatched and get global-not-found, always in Hebrew, because the
proxy did not run and no locale header was set.

**Root cause, item 3.** `src/components/locale-switch.tsx` builds the href from `usePathname()`
only, so the query string is dropped.

**Root cause, item 4.** `src/app/[locale]/states.test.tsx` renders `ErrorPage` (which calls
`useTranslations`) inside a bare `NextIntlClientProvider` with no `timeZone`. use-intl
(`use-intl/dist/esm/development/react.js:83-86`) reports `ENVIRONMENT_FALLBACK` once per process
when it renders on the server without a time zone. **The running app does not hit this**:
next-intl's server `NextIntlClientProvider` passes `timeZone: await getTimeZone()`, which falls
back to the server's zone (`next-intl/.../NextIntlClientProviderServer.js`,
`server/react-server/getConfig.js:11`). It is a test-fixture problem only. The default vitest
reporter in v5 hides the stderr of passing tests. `--reporter=verbose` shows it, and so does the
T004 verifier's run.

**Planner experiment (reverted; `git status` clean afterwards).** I applied the three changes
below temporarily and ran `next build && next start` and `next dev`: `dynamicParams = false`,
the malformed-path rewrite in the proxy, and the static-file check moved from the matcher into
the proxy. Every row in the table above became a 404 with the right `lang`, `dir`, title and
`h1`. `/en/%ZZ`, `/en/%ZZ.txt` and `/en/does-not-exist` were English; the rest were Hebrew.
`/`, `/en` and `/he` (307 to `/`) were unchanged. A temporary `public/robots.txt` was still
served with 200 `text/plain`. `dynamicParams = false` alone already fixed item 2 under
`next start`.

### Decisions (planner)

1. **`/%ZZ` gets the localized not-found page (404), not a 400.** The reasons:
   - It reuses the existing `NotFound.*` keys, so there is no new Hebrew.
   - It is Hebrew RTL by default, with a way home.
   - It matches what `/he/%ZZ`, `/x/%ZZ` and `/api/%ZZ` already return.
   - To someone who followed a garbled link, the page simply does not exist.

   Rejected: a 400. It is the protocol-pure answer (RFC 3986), and it is what next-intl intends.
   But Next 16.4.6's 400 is the English pages-router `_error` page, which is the thing that
   turns into the 500 in production. A localized 400 page would need new Hebrew copy ("the
   address is malformed") and a second page mechanism, because global-not-found always answers
   404. If the owner prefers 400 semantics, that is a new task with new strings for the owner
   to approve.
2. **Malformed paths are handled in the proxy, before next-intl.** If `decodeURI(pathname)`
   throws, the proxy does three things:
   - It **rewrites** (no redirect) to the locale-prefixed path with every `%` escaped as `%25`.
     `/%ZZ` becomes `/he/%25ZZ`, `/en/%ZZ` becomes `/en/%25ZZ`, and `/en%ZZ` becomes
     `/he/en%25ZZ`.
   - It sets `x-next-intl-locale` to the locale read from the raw first segment
     (`localeFromPathname`, default `he`).
   - It does not call next-intl for that request.

   Next then decodes `%25ZZ` to the literal `%ZZ`, finds no route, and renders global-not-found
   in the right language. Rejected: passing a re-encoded `NextRequest` to next-intl. Tried in
   the experiment, next-intl answers that with a 307 redirect to `/%25ZZ`. That changes the
   address bar and adds a round trip, and it emits hreflang `link` headers for a garbage URL.
3. **The static-file exclusion moves from the matcher into the proxy code.** The matcher keeps
   only the prefix exclusions, `"/((?!api/|trpc/|_next/|_vercel/).*)"`. In the proxy:
   - The malformed-path check runs first.
   - Then a path that ends in one of today's static-file extensions returns
     `NextResponse.next()`, with `x-next-intl-locale` set from the path. A file in `public/` is
     served as before. A missing one gets the not-found page in the URL's language, so
     `/en/x.json` is English.
   - Everything else goes to next-intl as today.

   This is what makes `/%ZZ.txt` a 404, because the proxy must run to see it. Rejected,
   simpler: keep the matcher as it is and accept that `/%ZZ.txt`-style URLs (malformed plus a
   static extension) stay 500 and `/en/x.json` stays Hebrew. I rejected it because the board
   item is "no 500 on a malformed URL", and the cost is about five lines. The price is that the
   proxy now runs, and returns at once, for every public-file request (not for `/_next/`).
4. **Proxy-skipped single-segment paths get global-not-found through
   `export const dynamicParams = false` in `src/app/[locale]/layout.tsx`.** Only `he` and `en`
   (from `generateStaticParams`) are valid `[locale]` values. Any other value is unmatched, so
   Next renders `global-not-found.tsx` on the server: status 404, `lang`, `dir`, title and text
   in the HTML. The `hasLocale` check and its `notFound()` stay as a defence. Rejected: a root
   `app/not-found.tsx`. There is no root layout (the `<html>` lives in `[locale]/layout.tsx`),
   and a thrown `notFound()` still gives the empty shell in 16.4.6. Also rejected: a `[...rest]`
   catch-all; the reference doc already says to use global-not-found instead.
5. **The locale switch keeps the query string.** A small pure helper builds the href:
   `getPathname({ href: pathname, locale: target })`, plus `?` and the search string when it is
   not empty. It does not keep the `#hash` (that is out of scope). The component reads
   `useSearchParams()` from `next/navigation`. `/he` and `/en` are prerendered (SSG), and
   `useSearchParams` in a prerendered route must sit under a `<Suspense>` boundary, or
   `next build` fails ("Missing Suspense boundary with useSearchParams"; Next docs
   `01-app/03-api-reference/04-functions/use-search-params.md`, "Prerendering"). So
   `LocaleSwitch` renders `<Suspense fallback={<the same link without the query>}>`.

   As a result, **under `next start` the server HTML has the query-less href and the browser
   fills in the query after hydration.** In `next dev` the server HTML already has it, because
   dev does not suspend (same doc). The fallback must look identical, so there is no layout
   shift. Rejected: making the pages dynamic to read `searchParams` on the server. It gives up
   the static `/he` and `/en` for a link.
6. **The vitest warning is fixed in the test, not in the app.** `states.test.tsx`'s `render`
   helper passes a fixed IANA `timeZone` to `NextIntlClientProvider`, for example
   `"Asia/Jerusalem"`. That value is a test fixture, not a product default. The helper also
   passes an `onError` that records errors, and each test asserts that nothing was recorded,
   so a future next-intl warning fails the test instead of scrolling past. Rejected: a global
   `timeZone` in `src/i18n/request.ts`. The app does not warn today, and
   `.claude/rules/web.md` says dates show in the business's time zone. Choosing a global
   default is a product decision for when dates first appear (T008 adds the business time
   zone). No date is rendered yet.

### In scope
- `src/proxy.ts`. A default-exported proxy function wraps `createMiddleware(routing)` and does
  three things, in this order:
  1. The malformed-path rewrite (decision 2).
  2. The static-file early return with the locale header (decision 3).
  3. next-intl.

  The new matcher is `"/((?!api/|trpc/|_next/|_vercel/).*)"`. The function keeps a comment
  saying that T007's session refresh goes after the early returns.
- A pure, unit-tested module for the path logic, for example `src/proxy-paths.ts`:
  - `isStaticFilePath(pathname)`: today's extension list, unchanged.
  - `malformedPathRewrite(pathname)`: returns `{ locale, pathname }` or `null`.

  Build the rewrite URL from `request.nextUrl.clone()` and set only its `pathname`, which is
  the same way next-intl builds its own rewrites. Never build it from a string that could start
  with `//`.
- `export const dynamicParams = false` in `src/app/[locale]/layout.tsx`, with a one-line comment
  that it routes unknown first segments to global-not-found and is not available if
  `cacheComponents` is ever enabled.
- `src/components/locale-switch.tsx` plus a pure href helper (for example
  `src/i18n/switch-href.ts`) with a Suspense fallback (decision 5).
- `src/app/[locale]/states.test.tsx`: `timeZone` and the `onError` collector (decision 6).
- Tests: the helper and proxy tests listed under Test plan. Update `src/proxy.test.ts` for the
  new matcher.
- Docs:
  - `apps/web/README.md`, "Routing details worth knowing": what the proxy skips now, what a
    malformed URL shows, that `/foo.txt` no longer gets a bare shell, what `dynamicParams = false`
    is for, and the Suspense note for the switch.
  - `docs/references/web-i18n-rtl.md`, two Gotchas lines only: the "Paths the proxy matcher
    skips" line, plus one new line on next-intl's malformed-path bail-out and Next 16.4.6's
    400/500. See Open questions.

### Out of scope
- A page that calls `notFound()` itself, which still gets the empty `__next_error__` shell, and
  the `(shell)` soft-200. That is a separate, documented Next 16.4.6 limit, and no page does it.
- Locale for `/api/*`, `/trpc/*`, `/_vercel/*`. The proxy still does not run there, so those
  404s stay Hebrew.
- Adding a real `robots.txt`, `favicon.ico` or any file to `public/`.
- Keeping the `#hash` in the switch. The link in `global-not-found.tsx`, which goes to the other
  language's home page, does not change.
- A global next-intl `timeZone` or `now`, and any date formatting.
- Any new or changed message key or Hebrew text.
- Upgrading Next or next-intl, removing `experimental.globalNotFound` or `skipProxyUrlNormalize`.
- T007's session logic in the proxy. `next build` in `make verify` (T005). Playwright (T013).
- `apps/api`, `packages/api-contracts`, `scripts/verify.sh`, the `Makefile`, `tasks/BOARD.md`,
  `HANDOFF.md`.

### Acceptance criteria
How to check:
- **dev:** `pnpm --filter @aibos/web dev`, at `http://127.0.0.1:3000`.
- **start:** `pnpm --filter @aibos/web build && pnpm --filter @aibos/web start`, also at
  `http://127.0.0.1:3000`.
- **Check every HTTP criterion on both servers.** The 500 appears only under `start`.
- **Probe:** `curl -s -o body -w '%{http_code}' URL`, then `grep -oE '<html[^>]*>'`, `<title>`
  and `<h1>` on the body.
- **Text check:** where a criterion says "Hebrew not-found", status is 404, the HTML has
  `<html lang="he" dir="rtl">`, `<title>` is `he.json` `NotFound.pageTitle` and the `h1` is
  `NotFound.title`. "English not-found" means the same with `lang="en" dir="ltr"` and `en.json`.

1. Malformed encoding, unprefixed. `/%ZZ`, `/a%ZZ`, `/%E0%A4%A`, `/%`, `/en%ZZ`, `/api%ZZ` and
   `/_vercel%ZZ` each give the **Hebrew not-found** on dev and start. None of them gives a 500
   or a 400.
2. Malformed encoding, with a locale prefix. `/en/%ZZ` and `/en/a/%ZZ` give the
   **English not-found**. `/he/%ZZ` gives the **Hebrew not-found**.
3. Malformed encoding with a static-file extension. `/%ZZ.txt` gives the **Hebrew not-found**,
   and `/en/%ZZ.png` gives the **English not-found**.
4. No redirect for a malformed URL. `curl -si 'http://127.0.0.1:3000/%ZZ'` shows status 404,
   no `location` header and no `link: …hreflang` header.
5. The rewrite cannot leave the origin.
   - Start a canary: `python3 -m http.server 3457 --bind 127.0.0.1`.
   - Send `curl -si -H 'Host: 127.0.0.1:3457' 'http://127.0.0.1:3000/%ZZ'` and
     `curl -si -H 'X-Forwarded-Host: 127.0.0.1:3457' 'http://127.0.0.1:3000/%ZZ'`, on start.
   - The canary logs no request. Both answers are 404.
   - `curl -si 'http://127.0.0.1:3000//evil.example/%ZZ'` and
     `curl -si 'http://127.0.0.1:3000/%5Cevil.example/%ZZ'` give 404 with no `location`
     header.
6. Proxy-skipped single-segment paths. `/robots.txt`, `/foo.txt`, `/x.png`, `/favicon.ico` and
   `/site.webmanifest` each give the **Hebrew not-found**, rendered on the server, on dev and
   start. `grep -c '__next_error__'` on each body prints 0.
7. Proxy-skipped paths with a locale prefix. `/en/x.json` and `/en/a/b.png` give the
   **English not-found**. `/api/x`, `/trpc/a` and `/_vercel/x` are unchanged: they give the
   **Hebrew not-found**.
8. A real public file is still served. The verifier writes a temporary
   `apps/web/public/t015-check.txt` containing `ok`, then restarts the start server to be safe.
   `curl -si http://127.0.0.1:3000/t015-check.txt` gives 200, `content-type: text/plain…` and
   body `ok`. The verifier deletes the file afterwards, and `git status` is clean.
9. No regressions, on dev and start:
   - `/` gives 200 Hebrew with `h1` `Home.title`; `/en` gives 200 English.
   - `/he` gives 307 with `location: /`.
   - `/?x=1` gives 200 Hebrew.
   - `/does-not-exist` gives the Hebrew not-found; `/en/does-not-exist` gives the English one.
   - `/users/jane.doe` and `/apiary` give the Hebrew not-found.
   - `curl -sI /` and `curl -sI /en` each print 0 `set-cookie` lines.
   - The page loads its CSS: the screenshot under AC 13 is styled.
10. The build keeps static pages. `pnpm --filter @aibos/web build` exits 0, prints no
    "Missing Suspense boundary" error, and its route list still shows `● /he` and `● /en`.
11. The switch keeps the query in the server HTML in dev. Each check pulls out the switch link
    with `grep -oE '<a [^>]*hrefLang="[a-z]+"[^>]*>'`:
    - `/en?x=1&y=2` gives `href="/?x=1&amp;y=2"`.
    - `/?q=%D7%90` gives `href="/en?q=%D7%90"`, the same encoded value.
    - `/en` gives `href="/"`, and `/` gives `href="/en"`: no `?` when there is no query.
12. The switch keeps the query in a real browser under start.
    - The server HTML of `/en?x=1` (curl) shows `href="/"`. That is the prerendered fallback,
      and it is expected.
    - After hydration the link is `/?x=1`. Check with
      `"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless --virtual-time-budget=5000 --dump-dom 'http://127.0.0.1:3000/en?x=1' | grep -oE '<a [^>]*hreflang="he"[^>]*>'`,
      which shows `href="/?x=1"`.
    - Clicking the switch in a browser lands on `/?x=1`, in Hebrew, `dir="rtl"`.
13. The switch looks the same before and after hydration. Take screenshots of `/en?x=1` and
    `/?x=1` under start, at 1280 px and at the narrowest width headless Chrome allows (T004
    found it would not go below about 500 px; use CDP device emulation for 390 px as T004's
    verifier did). The header has the switch at the inline end, the same text as on `/en` and
    `/`, and no shift. Also take one screenshot each of `/robots.txt` (Hebrew RTL not-found) and
    `/en/%ZZ` (English LTR not-found). Save them in `tasks/evidence/T015/`.
14. The unit tests are clean.
    - `pnpm --filter @aibos/web exec vitest run --reporter=verbose 2>&1 | grep -c ENVIRONMENT_FALLBACK`
      prints `0`.
    - The same run piped to `grep -c '^stderr |'` prints `0`.
    - All tests pass.
    - Removing the `timeZone` from the test helper (scratch, reverted) makes a states test
      fail. The builder shows this once in the build log.
15. No new user-facing strings. `git diff main -- apps/web/messages` is empty, and
    `pnpm --filter @aibos/web exec eslint .` is clean (the hard-coded-text rule).
16. The docs match the code. `apps/web/README.md` no longer says that `/foo.txt` gets "a bare
    404 shell". It describes the decisions on malformed URLs, skipped paths, `dynamicParams`
    and the switch's Suspense fallback.
17. `make verify` prints `RESULT: pass`. The known `SKIP` stages are listed as `SKIP`, not
    counted as passes.

### Files likely touched
- `apps/web/src/proxy.ts`
- `apps/web/src/proxy.test.ts`
- `apps/web/src/proxy-paths.ts` (new)
- `apps/web/src/proxy-paths.test.ts` (new)
- `apps/web/src/app/[locale]/layout.tsx` (one export plus a comment)
- `apps/web/src/components/locale-switch.tsx`
- `apps/web/src/i18n/switch-href.ts` (new)
- `apps/web/src/i18n/switch-href.test.ts` (new)
- `apps/web/src/app/[locale]/states.test.tsx`
- `apps/web/README.md`
- `docs/references/web-i18n-rtl.md` (Gotchas, two lines; see Open questions)
- `tasks/evidence/T015/` (verifier screenshots)

Not touched: `apps/web/messages/*`, `apps/web/next.config.ts`, `apps/web/src/app/global-not-found.tsx`,
`packages/ui`, anything outside `apps/web` except the reference doc and the task file.

### Test plan
Layers: **unit (vitest)**, plus manual HTTP and browser checks by the verifier (the `ui` rule in
`docs/process/testing.md`). There is no integration, e2e or eval layer: Playwright arrives with
T013.

- `proxy-paths.test.ts`:
  - `malformedPathRewrite`:
    - `/%ZZ` → `{ locale: "he", pathname: "/he/%25ZZ" }`.
    - `/en/%ZZ` → `en`, `/en/%25ZZ`.
    - `/he/%ZZ` → `he`, `/he/%25ZZ`.
    - `/en%ZZ` → `he`, `/he/en%25ZZ`.
    - `/%E0%A4%A` → `/he/%25E0%25A4%25A`.
    - `/%` → `/he/%25`.
    - `/%ZZ.txt` → `/he/%25ZZ.txt`.
    - `//evil.example/%ZZ` and `/%5Cevil/%ZZ`: the result starts with `/he/`, and
      `new URL(result, "http://127.0.0.1:3000").host` is `127.0.0.1:3000`.
    - Well-formed paths return `null`: `/`, `/en`, `/%D7%90`, `/a%25b`, `/users/jane.doe`.
  - `isStaticFilePath`:
    - True for `/robots.txt`, `/favicon.ico`, `/en/a/b.png` and `/site.webmanifest`.
    - Case: today's regex is case-sensitive. Keep it that way, and pin it with a test that
      `/x.png` is true and `/x.PNG` is false.
    - False for `/users/jane.doe`, `/`, `/en`, `/apiary`.
- `proxy.test.ts`:
  - Update the matcher table. `/robots.txt` and `/favicon.ico` are now matched.
    `/api/health`, `/trpc/a`, `/_next/static/x.js` and `/_vercel/insights` are still skipped.
    `/api-keys` and `/apiary` are still matched.
  - If `next/server`'s `NextRequest` loads under vitest, also test the proxy function with
    next-intl mocked:
    - A malformed path returns a rewrite (the `x-middleware-rewrite` header ends with
      `/he/%25ZZ`, and the request-header override carries `x-next-intl-locale: he`). The
      next-intl mock is not called.
    - `/en/x.json` returns `next()` with the `en` header, and the mock is not called.
    - `/en/orders` calls the mock.

    If `next/server` does not load, say so in the build log and rely on the helper tests plus
    AC 1–8.
- `switch-href.test.ts`:
  - `("/", "", "en")` → `/en`.
  - `("/", "", "he")` → `/`.
  - `("/orders", "a=1&b=2", "en")` → `/en/orders?a=1&b=2`.
  - `("/", "q=%D7%90", "en")` → `/en?q=%D7%90`.
  - Repeated keys `a=1&a=2` are kept in order.
  - An empty search gives no trailing `?`.
- `states.test.tsx`: the render helper passes `timeZone` and `onError`. Every existing case
  also asserts that no next-intl error was recorded.
- Verifier: AC 1–13 as written, on both servers, with screenshots in `tasks/evidence/T015/`.

### Review panel
One round, all in parallel (`docs/process/workflow.md`, "The review panel"). `reviewer` always;
each specialist with one line of reason.

- `reviewer`: code, the brief met, scope kept to the four items, the simplest design, and the
  README and reference doc matching the code.
- `ux-reviewer` (required by the `ui` tag): Hebrew RTL and English LTR on the not-found pages
  for every new path class, the switch's look before and after hydration (no shift), no new
  strings.
- `security-reviewer`: the diff changes the proxy, which is the public request edge, and builds
  a rewrite URL from the raw, undecodable request path. That is an SSRF and open-redirect
  surface (an external rewrite target is proxied by Next). Also `skipProxyUrlNormalize` is on,
  so the proxy sees the raw URL (T004 review Code #10). The table requires this agent for "a
  public endpoint". The task is not tagged `security`, so no owner approval follows from it.
- Not proposed: `qa-reviewer`. No `schema`, `security` or `ai` tag, and no new test layer or
  `make verify` stage.

### Risks and invariants at stake
- **Invariant 14** (no hard-coded user-facing strings; each screen renders in `he` RTL and
  `en`). The fix must reuse the `NotFound.*` keys, and every new not-found path class must be
  checked in both languages (AC 1–7, 13).
- **Hebrew RTL is the default.** Any path with no locale prefix must resolve to `he`, `rtl`.
- **Rewrite target.** It must always be same-origin and start with `/he/` or `/en/`. A
  protocol-relative or absolute target would make Next fetch from another host. Use
  `request.nextUrl.clone()` and set only `pathname` (AC 5).
- **The proxy now runs on static-file paths.** T007 must put the session refresh after the
  early returns, or every image request refreshes the session. Leave a comment in `proxy.ts`
  saying so; the orchestrator should carry it into T007's brief.
- **`dynamicParams = false`** is not available with `cacheComponents` (Next docs, route segment
  config). Turning that on later would silently bring back the empty shell for `/robots.txt`.
  The comment in `layout.tsx` and the README note cover it.
- **`useSearchParams` without `<Suspense>`** breaks `next build`, and `make verify` does not run
  `next build` until T005. The builder must run `pnpm --filter @aibos/web build` and paste the
  output (AC 10). The fallback must render the same markup as the hydrated link, apart from the
  href, to avoid a layout shift and a hydration mismatch.
- **`x-next-intl-locale`** is next-intl's internal header (`HEADER_LOCALE_NAME` in
  `next-intl/dist/esm/development/shared/constants.js`). `global-not-found.tsx` already relies
  on it, and now the proxy writes it too. If next-intl renames it, both break together. Keep
  the name in one constant.
- **Dev-server noise.** In the planner's experiment, the dev log showed
  `MaxListenersExceededWarning: … 11 close listeners added to [ServerResponse]` after about 11
  requests. Unchanged `main` showed none after 30. The cause is unknown: it could be the
  rewrite path or the proxy running on more paths. The builder and verifier count it in the dev
  log after the AC sequence and report it. If it comes from this change, find out why before
  shipping.
- `experimental.globalNotFound` stays load-bearing, and more paths now depend on it.

### Read first
- `CLAUDE.md`, `.claude/rules/web.md`
- `apps/web/README.md` (all, especially "Routing details worth knowing")
- `tasks/T004-web-skeleton.md`:
  - Review, Code #4, #7 and #10.
  - Verification, "Other findings" (the `/%ZZ` 500, `/robots.txt`, the vitest warning).
  - Outcome, follow-ups.
- `docs/references/web-i18n-rtl.md`, Gotchas (`skipProxyUrlNormalize`, the empty 404 shell,
  global-not-found).
- The Next docs shipped in the installed package, under
  `node_modules/.pnpm/next@16.4.6*/node_modules/next/dist/docs/01-app/03-api-reference/`:
  - `03-file-conventions/02-route-segment-config/dynamicParams.md`
  - `03-file-conventions/not-found.md` (the `global-not-found.js` section)
  - `04-functions/use-search-params.md` ("Prerendering", the Suspense note)
- next-intl middleware source:
  `node_modules/.pnpm/next-intl@4.16.2*/node_modules/next-intl/dist/esm/development/middleware/middleware.js`
  (the decode bail-out, lines 13–20) and `middleware/utils.js` (`decodePathname`).
- `docs/process/testing.md` ("Verifying user-facing work"), `docs/process/definition_of_done.md`

### Open questions
- **Orchestrator:** may T015 edit `docs/references/web-i18n-rtl.md`, the two Gotchas lines? It
  is outside `apps/web`, but CLAUDE.md says to fix a doc when it disagrees with the code, and
  the "Paths the proxy matcher skips" line becomes wrong. If not, record a follow-up. **Work can
  start either way.**
  *Answer (task-session orchestrator, 2026-11-28): yes. CLAUDE.md says to fix the doc as part of
  the task; only the two Gotchas lines; no other session owns that file.*
- **Owner:** none. No new Hebrew text is needed; every page reuses the `NotFound.*` keys. If the
  owner wants a 400 page for malformed URLs instead of the not-found page (decision 1), that
  would need new Hebrew copy for the owner to write or approve, and is a separate task.

### Owner approval
Needed? No. The tag is `ui` only: no `schema`, `security`, `paid` or `owner` tag, no scope
change, and no new strings. · Given on: —

---

## Build log — written by `builder`

### What was built
- `apps/web/src/proxy-paths.ts` (new): `LOCALE_HEADER` constant, `isStaticFilePath` (today's extension list, case-sensitive) and `malformedPathRewrite` (null for a decodable path; otherwise the locale from the raw first segment and the `/he/` or `/en/` path with every `%` escaped as `%25`).
- `apps/web/src/proxy.ts`: the default export is now a function: malformed rewrite, then static-file early return, then next-intl. The matcher keeps only the four prefix exclusions. A comment says T007's session refresh goes after the early returns.
- `apps/web/src/app/[locale]/layout.tsx`: `export const dynamicParams = false` with a comment.
- `apps/web/src/i18n/switch-href.ts` (new) and `components/locale-switch.tsx`: the switch keeps the query string; the `useSearchParams` part sits in a `<Suspense>` whose fallback is the same link without the query.
- `apps/web/src/app/[locale]/states.test.tsx`: the `render` helper passes `timeZone="Asia/Jerusalem"` and an `onError` collector; every case asserts nothing was collected.
- Tests: `proxy-paths.test.ts`, `switch-href.test.ts` (new); `proxy.test.ts` rewritten (new matcher table plus the proxy function with next-intl mocked; `next/server` loads under vitest).
- Docs: `apps/web/README.md` (routing details, file table) and two Gotchas lines of `docs/references/web-i18n-rtl.md`.
- Evidence: `tasks/evidence/T015/` (eight screenshots: `/en?x=1` and `/?x=1` at 1280 and 390 px, `/en` and `/` at 1280, `/robots.txt` Hebrew not-found, `/en/%ZZ` English not-found).

### Decisions and deviations from the brief
1. **The rewrite URL is `new URL(request.url)` with `pathname` set, not `request.nextUrl.clone()`.** The brief said to clone `nextUrl`. Under `next start -H 127.0.0.1` that URL names `localhost`; Next took the rewrite for another host, fetched it from `http://localhost:3000/he/%25ZZ`, and next-intl answered that with a 307 to `/%25ZZ`. `new URL(request.url)` is what next-intl itself uses. Found by running it (AC 1 failed first); noted in `proxy.ts`, the README and the reference doc. (The first version of the unit test could not pin this; the fix pass below does.)
2. **(Reversed in the fix pass.)** The first version set `x-next-intl-locale` on static-file paths only for `/en/...`; the reviewers found that a client-sent header then picked the language of a Hebrew path's 404. The header is now always set, as the brief said.
3. **AC 5, `//evil.example/%ZZ`:** the answer is a 308 with `location: /evil.example/%ZZ`, not a 404 with no `location`. It is Next's own duplicate-slash redirect, before the proxy, and it does the same for a well-formed `//evil.example/x` (308 to `/evil.example/x`). The location is relative, so it stays on the origin; following it gives a 404 Hebrew page. `/%5Cevil.example/%ZZ` gives 404 with no `location`. The Host and X-Forwarded-Host canary requests both gave 404, and the canary log had no request from them.
4. **AC 6, `/favicon.ico` on `next dev`:** a 404 with an empty body, not the Hebrew page. `next/dist/server/lib/router-server.js:618-619` short-circuits `/favicon.ico` in dev when no file matches. `next start` gives the Hebrew not-found. Not changed by this task.
5. Comments in `proxy-paths.ts` say the `LOCALE_HEADER` name is also read by `global-not-found.tsx`, which I was told not to touch, so the literal still lives in two places. A one-line follow-up could make `global-not-found.tsx` import the constant.
6. AC 14 scratch check: with `timeZone` removed, the first states test fails with `ENVIRONMENT_FALLBACK: There is no timeZone configured...` (only the first one, because use-intl reports once per process). Reverted; `git diff` of the test shows the `timeZone` back.

### `make verify` output
```
== doctor ==  ... == lint ==  (ruff: All checks passed!, prettier: All matched files use Prettier code style!)
== typecheck ==  (apps/web: Types generated successfully, mypy and tsc clean)
== test ==  112 passed (api); api-contracts 2, ui 7, web 91 passed (10 files)
== secrets ==  no leaks found
== integration ==  SKIP integration - not implemented yet, delivered by T014
== tenant isolation ==  SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==  in sync (openapi.json, src/schema.ts)
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
RESULT: pass
```
Build (AC 10): `pnpm --filter @aibos/web build` exit 0, no "Missing Suspense boundary", route list `ƒ /_not-found`, `/[locale]` with `● /he` and `● /en`, `ƒ Proxy (Middleware)`.
AC 14: `vitest run --reporter=verbose | grep -c ENVIRONMENT_FALLBACK` prints 0; `grep -c '^stderr |'` prints 0.
AC 15: `git diff main -- apps/web/messages` is empty; `eslint .` clean (part of `make lint`).

HTTP probes (status, `<html>`, h1), on `next start` and `next dev` unless noted:
- `/%ZZ`, `/a%ZZ`, `/%E0%A4%A`, `/%`, `/en%ZZ`, `/api%ZZ`, `/_vercel%ZZ`, `/he/%ZZ`, `/%ZZ.txt`: 404, `lang="he" dir="rtl"`, Hebrew title and h1.
- `/en/%ZZ`, `/en/a/%ZZ`, `/en/%ZZ.png`: 404, `lang="en" dir="ltr"`, English title and h1.
- `/robots.txt`, `/foo.txt`, `/x.png`, `/site.webmanifest`: 404 Hebrew, `__next_error__` count 0. `/favicon.ico`: Hebrew on start, empty 404 on dev (decision 4).
- `/en/x.json`, `/en/a/b.png`: 404 English. `/api/x`, `/trpc/a`, `/_vercel/x`: 404 Hebrew.
- `/` 200 Hebrew, `/en` 200 English, `/?x=1` 200, `/he` 307 `location: /`, `/does-not-exist` and `/users/jane.doe` and `/apiary` Hebrew 404, `/en/does-not-exist` English 404; 0 `set-cookie` lines on `/` and `/en`.
- AC 4: `curl -si /%ZZ` on both servers: 404, no `location`, no `link` hreflang header (dev has a `Link: <css>; rel=preload` header, not hreflang).
- AC 8 (start): temporary `public/t015-check.txt`, server restarted: `200`, `Content-Type: text/plain; charset=UTF-8`, body `ok`; file and the `public/` folder removed.
- AC 11 (dev): `/en?x=1&y=2` gives `href="/?x=1&amp;y=2"`, `/?q=%D7%90` gives `href="/en?q=%D7%90"`, `/en` gives `href="/"`, `/` gives `href="/en"`.
- AC 12 (start): curl of `/en?x=1` shows `href="/"`; headless Chrome `--dump-dom` shows `href="/?x=1"` (and `/en?q=%D7%90` for the Hebrew page, `/?x=1&amp;y=2` for two keys). Clicking the switch in the browser pane on `/en?x=1` landed on `http://127.0.0.1:3000/?x=1` with `lang="he" dir="rtl"`.
- AC 13: the switch's bounding box is identical on `/en?x=1` and `/en` (x 943.4, y 12, 56.6 by 32 at 1280 px) and on `/?x=1` and `/` (x 280, 69.8 by 32); at 390 px (CDP device emulation) it sits at the inline end with the same size on both URLs.

### Not done / open questions
- **`MaxListenersExceededWarning` in `next dev`: caused by this change, explained, dev only.** In a fresh dev server, each request for `/robots.txt`, `/foo.txt`, `/x.png` or `/site.webmanifest` logs one warning ("11 close listeners added to [ServerResponse]"), and these requests are logged twice. `next start` logs none (0 after the same requests). Isolation, each on a fresh dev server: original proxy and layout 0; original proxy with `dynamicParams = false` 0; new proxy without `dynamicParams = false` 0; new proxy with `dynamicParams = false` 9 for 9 requests (also with the locale header removed). So it needs both: the proxy running on a one-segment path and `dynamicParams = false` making `[locale]` unmatched. The `--trace-warnings` stack ends in Next's `DevServer.renderErrorToResponseImpl` and `pipeToNodeResponse`, repeated through about eleven nested `invokeRender` and `handleRequest` frames: it is Next's dev error render re-entering itself for that one response, not a listener leak across requests. Counted after the AC probes: 4 warnings in the first run through all AC paths (one per such path), 0 for every other path. I did not find a way to keep AC 6 without it. Documented in the README. The reviewer may want to judge whether the dev noise is acceptable.
- AC 5 and AC 6 differ from the brief as in decisions 3 and 4. AC 1 to 4, 7 to 17 are met as written.
- Nothing pushed. All servers I started (dev, start, the canary on 3457, headless Chrome) are stopped.

### Fix pass (after the review panel, one round)
- Code #1 and Security #1: the static-file early return always sets `x-next-intl-locale` through `withLocaleHeader`, Hebrew too; the comment is corrected. New `proxy.test.ts` case: `/robots.txt` with a client header `x-next-intl-locale: en` ends with `he` in the request-header override. On `next start`, `curl -H 'x-next-intl-locale: en' /robots.txt` now gives `lang="he" dir="rtl"`.
- Code #2: new `apps/web/src/proxy-host.test.ts` stubs `__NEXT_NO_MIDDLEWARE_URL_NORMALIZE=1` (what `skipProxyUrlNormalize` defines; read when `NextRequest` is built, so `vi.stubEnv` in `beforeAll` is enough) and asserts the `x-middleware-rewrite` host is `127.0.0.1:3000`. Scratch check: with `proxy.ts` using `request.nextUrl.clone()`, that test fails (`Expected: "127.0.0.1:3000"`, `Received: "localhost:3000"`) and the other 21 pass; reverted.
- Code #3: the `layout.tsx` comment and the README now say `dynamicParams = false` applies to the whole `[locale]` route tree in Next 16.4.6 (`next/dist/build/static-paths/app.js:708-711`): a future child page with its own `generateStaticParams` will 404 params it did not generate, and its own `dynamicParams = true` cannot undo it.
- Code #4: README and the `proxy.ts` comment say the proxy runs twice per request for a one-segment static-file path under `next start` too (only the warning is dev-only), so anything T007 adds must be safe to run twice and go after the early returns. This also corrects the Open-questions entry above, which called the re-entry a dev effect.
- Security #2: the `proxy.ts` T007 comment now says the proxy's session refresh is a convenience, not the auth gate; protected pages and route handlers check the session server-side.
- Results: `vitest run --reporter=verbose`: `grep -c ENVIRONMENT_FALLBACK` 0, `grep -c '^stderr |'` 0, 93 tests in 11 files pass. `pnpm --filter @aibos/web build` exit 0, no "Missing Suspense boundary", `● /he` and `● /en` kept. `make verify`: `RESULT: pass`, with integration (T014), tenant isolation (T009) and LLM replay (T104) as SKIP, contract-check in sync, no secrets leaks. Servers stopped.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

Panel on commit 5b3419e: `reviewer`, `ux-reviewer`, `security-reviewer`, in parallel. Each agent
returned its table and the orchestrator copied it here (condensed), so that no two agents edited
this file at once.

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `apps/web/src/proxy.ts:41` (deviation 2) | The static-file early return sets `x-next-intl-locale` only for `/en/…`, so on an unprefixed path a client-sent header picks the 404's language. The brief said to always set it. | `next start`: `curl -H 'x-next-intl-locale: en' /robots.txt` gives `lang="en"`. | fixed in 1ee6ce8 |
| 2 | minor | `apps/web/src/proxy.test.ts:41,50` | The build log says the unit test cannot pin deviation 1. It can: with `process.env.__NEXT_NO_MIDDLEWARE_URL_NORMALIZE` set (what `skipProxyUrlNormalize` defines), `NextRequest` keeps `127.0.0.1`. Today, reverting to `nextUrl.clone()` passes every test. | Change `proxy.ts:31` to `request.nextUrl.clone()`: 20/20 still pass. A test with the env set and asserting the rewrite host is `127.0.0.1:3000` fails on that change. | fixed in 1ee6ce8 |
| 3 | minor | `apps/web/src/app/[locale]/layout.tsx:16-19`, `apps/web/README.md:78` | The comment says `dynamicParams = false` limits only the first segment. In Next 16.4.6 it applies to the whole route (`next/dist/build/static-paths/app.js:708-711`): a future child page with its own `generateStaticParams` 404s every param it did not generate, and its own `dynamicParams = true` cannot undo it. | Read `static-paths/app.js:708-713`. | fixed in 1ee6ce8 |
| 4 | minor | `apps/web/README.md:83-84`, build log | Docs say the re-entry is a dev effect. The proxy runs **twice** per request for a one-segment static-file path under `next start` too; only the warning is dev-only. | A counter in `proxy` logs two calls for `/robots.txt` under `next start`, one for `/en/x.json`. | fixed in 1ee6ce8 |

Deviations: 1 (`new URL(request.url)`) accepted — Host/X-Forwarded-* canary got nothing; 2
rejected (#1); 3 (`//evil.example/%ZZ` 308, Next's duplicate-slash redirect, relative location)
accepted — record AC 5's second bullet as amended; 4 (dev `/favicon.ico` empty 404) accepted;
dev-only `MaxListenersExceededWarning` acceptable (once per request, does not grow).

Verdict: ready for verification. 0 blocker, 0 major, 4 minor.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `apps/web/src/proxy.ts:41` (read at `global-not-found.tsx:17`) | Same as Code #1: a client-sent locale header reaches global-not-found on Hebrew static-file paths; the comment on line 40 is wrong then. Small impact: only `he`/`en` accepted, 404 is `private, no-store`. | `curl -H 'x-next-intl-locale: en' /robots.txt` gives `lang="en" dir="ltr"`. | fixed in 1ee6ce8 |
| 2 | minor | `apps/web/src/proxy.ts:21`, `:38-43` | The comment makes "session refresh after the early returns" the pattern for T007, so dotted paths (`/en/orders/x.json`) skip it. Not exploitable today (no auth). | Carry into T007's brief: the proxy refresh is a convenience, not the gate; every protected page and route checks the session on the server. | fixed in 1ee6ce8 (comment); carry into T007 brief |

Checked with no finding: SSRF via Host / X-Forwarded-Host / Forwarded (canary logged nothing;
`request.url` is Next's `initURL`, built from the configured host), path tricks (`//`, `\`,
`%2F`, `%5C`, dot segments, `%00`, CRLF), header injection, 15 KB paths (404), 70 KB (431, server
up), no ReDoS, `x-middleware-subrequest` bypass, the switch's query (re-encoded, no XSS).

Verdict: ready. 0 blocker, 0 major, 2 minor.

### UI/UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | note | `locale-switch.tsx:20-24`, `global-not-found.tsx:30` | Could not confirm the visible focus ring on the switch in the pane (synthetic Tab did not set `:focus-visible`); classes include `focus-visible:ring-3`. | Tab to the switch on `/en?x=1` in a real browser. | note; no change |
| 2 | note | `proxy-paths.ts:24-28` | `/EN/%ZZ`, `/EN/x.json` get the Hebrew not-found (locales are case-sensitive, as in next-intl). Not worse than before. | `curl /EN/%ZZ`, read `<html lang>`. | note; no change |
| 3 | note | `locale-switch.tsx` | Without JS / before hydration the switch href has no query (documented design; markup identical). | `curl /en?x=1` → `href="/"`. | note; no change |

Checked: every new path class gives 404 with the right `lang`/`dir`, title and `h1` under
`next start`; 375 px has no horizontal scroll and 44 px tap targets; switch markup identical
before and after hydration (`sameMarkup: true`, same rect); no new strings.

Verdict: ready. 0 blocker, 0 major, 0 minor, 3 notes.

---

## Verification — written by `verifier`

Verified at commit `cbd928c` (branch `task/T015-web-edge-cases`), 2026-11-28, Node 24.22.3, Next 16.4.6.
`next dev -H 127.0.0.1 -p 3000` and, after `pnpm --filter @aibos/web build`, `next start -H 127.0.0.1 -p 3000`.
Canary: `python3 -m http.server 3457 --bind 127.0.0.1`. Probe: `curl -s --path-as-is -o body -w '%{http_code}' URL`,
then `grep -oE` for `<html ...>`, `<title>`, `<h1>`, and `grep -c __next_error__` (0 everywhere below).
Output format: `path | status | <html> | <title> | <h1>`. Every server and the canary were stopped afterwards.

Abbreviations. HE = `404 | <html lang="he" dir="rtl"> | <title>הדף לא נמצא – AI Business OS</title> | <h1>הדף לא נמצא</h1>`
(matches `he.json` `NotFound.pageTitle` and `NotFound.title`). EN = `404 | <html lang="en" dir="ltr"> | <title>Page not found – AI Business OS</title> | <h1>Page not found</h1>`
(matches `en.json`). `dev` and `start` were probed separately; every row below was observed on both unless it says otherwise.

**AC1: PASS (dev and start).** `/%ZZ`, `/a%ZZ`, `/%E0%A4%A`, `/%`, `/en%ZZ`, `/api%ZZ`, `/_vercel%ZZ` each gave HE. No 500, no 400.
```
$ ./probe.sh /%ZZ /a%ZZ /%E0%A4%A /% /en%ZZ /api%ZZ /_vercel%ZZ        (same 7 lines on dev and start)
/%ZZ | 404 | <html lang="he" dir="rtl"> | <title>הדף לא נמצא – AI Business OS</title> | <h1 ...>הדף לא נמצא</h1> | next_error=0
(the other six identical apart from the path)
```

**AC2: PASS (dev and start).**
```
/en/%ZZ   | 404 | <html lang="en" dir="ltr"> | <title>Page not found – AI Business OS</title> | <h1 ...>Page not found</h1>
/en/a/%ZZ | 404 | <html lang="en" dir="ltr"> | <title>Page not found – AI Business OS</title> | <h1 ...>Page not found</h1>
/he/%ZZ   | 404 | <html lang="he" dir="rtl"> | <title>הדף לא נמצא – AI Business OS</title> | <h1 ...>הדף לא נמצא</h1>
```

**AC3: PASS (dev and start).**
```
/%ZZ.txt    | 404 | <html lang="he" dir="rtl"> | <title>הדף לא נמצא – AI Business OS</title> | <h1 ...>הדף לא נמצא</h1>
/en/%ZZ.png | 404 | <html lang="en" dir="ltr"> | <title>Page not found – AI Business OS</title> | <h1 ...>Page not found</h1>
```

**AC4: PASS (dev and start).** `curl -si --path-as-is 'http://127.0.0.1:3000/%ZZ' | grep -iE '^(HTTP|location|link)'`
- start: `HTTP/1.1 404 Not Found` (no `location`, no `link`; the full header block has only `x-middleware-rewrite: /he/%25ZZ`, a relative path, plus cache and content headers).
- dev: `HTTP/1.1 404 Not Found` and `Link: </_next/static/chunks/apps_web_src_app_globals_1wvyn-hyvojof.css>; rel=preload; as="style"` (a CSS preload, not hreflang; no `location`).

**AC5: PASS for bullets 1, 2 and 4; bullet 3 (`//evil.example/%ZZ`) AMENDED (accepted in review, deviation 3).** Run on start and again on dev, with a fresh canary and an empty log.
```
$ curl -si -H 'Host: 127.0.0.1:3457' 'http://127.0.0.1:3000/%ZZ' | grep -iE '^(HTTP|location)'
HTTP/1.1 404 Not Found
$ curl -si -H 'X-Forwarded-Host: 127.0.0.1:3457' 'http://127.0.0.1:3000/%ZZ' | grep -iE '^(HTTP|location)'
HTTP/1.1 404 Not Found
$ curl -si --path-as-is 'http://127.0.0.1:3000//evil.example/%ZZ' | grep -iE '^(HTTP|location)'
HTTP/1.1 308 Permanent Redirect
location: /evil.example/%ZZ
$ curl -s --path-as-is -L -o /dev/null -w '%{http_code} %{url_effective}\n' 'http://127.0.0.1:3000//evil.example/%ZZ'
404 http://127.0.0.1:3000/evil.example/%ZZ
$ curl -si --path-as-is 'http://127.0.0.1:3000/%5Cevil.example/%ZZ' | grep -iE '^(HTTP|location)'
HTTP/1.1 404 Not Found
$ cat canary.log        # after the Host and X-Forwarded-Host requests, start and dev
(0 lines)
```
The 308 is Next's own duplicate-slash redirect, with a relative same-origin `location`; following it gives a 404 on the same origin.

**AC6: PASS on start; AMENDED on dev for `/favicon.ico` only.**
```
start: /robots.txt, /foo.txt, /x.png, /favicon.ico, /site.webmanifest  -> each HE, next_error=0
dev:   /robots.txt, /foo.txt, /x.png, /site.webmanifest                -> each HE, next_error=0
dev:   /favicon.ico | 404 | none | none | none | next_error=0      (empty 404 body: Next's dev short-circuit, accepted)
```

**AC7: PASS (dev and start).**
```
/en/x.json | EN        /en/a/b.png | EN
/api/x | HE            /trpc/a | HE            /_vercel/x | HE
```

**AC8: PASS (start).** Created `apps/web/public/t015-check.txt` containing `ok`, started `next start` after it existed.
```
$ curl -si http://127.0.0.1:3000/t015-check.txt | grep -iE '^(HTTP|content-type)|^ok'
HTTP/1.1 200 OK
Content-Type: text/plain; charset=UTF-8
ok
```
Deleted `apps/web/public` afterwards; `git status --short` shows nothing but `tasks/evidence/T015/` files. Side observation: deleting the file while that server kept running made `/t015-check.txt` answer 500 (Next's startup list of public files, not changed by T015). After a restart it gave HE. See Extras.

**AC9: PASS (dev and start).**
```
/                  | 200 | <html lang="he" dir="rtl"> | <title>AI Business OS – פקידת קבלה דיגיטלית</title> | <h1>ברוכים הבאים</h1>
/en                | 200 | <html lang="en" dir="ltr"> | <title>AI Business OS – digital receptionist</title> | <h1>Welcome</h1>
/he                | 307, location: /
/?x=1              | 200 | <html lang="he" dir="rtl"> ... <h1>ברוכים הבאים</h1>
/does-not-exist    | HE        /en/does-not-exist | EN
/users/jane.doe    | HE        /apiary | HE
$ curl -sI / | grep -ci '^set-cookie'     -> 0       $ curl -sI /en | grep -ci '^set-cookie'  -> 0
```
Styled page: see the screenshots under AC13 (CSS loads).

**AC10: PASS.**
```
$ pnpm --filter @aibos/web build ; echo exit=$?     -> exit=0
$ grep -ciE 'Missing Suspense' build.log            -> 0
Route (app)
┌ ƒ /_not-found
└   /[locale]
  ├ ● /he
  └ ● /en
ƒ Proxy (Middleware)
```

**AC11: PASS (dev).** Switch link, server HTML (class attribute omitted here):
```
/en?x=1&y=2 -> <a hrefLang="he" lang="he" ... href="/?x=1&amp;y=2">
/?q=%D7%90  -> <a hrefLang="en" lang="en" ... href="/en?q=%D7%90">
/en         -> <a hrefLang="he" lang="he" ... href="/">
/           -> <a hrefLang="en" lang="en" ... href="/en">
```

**AC12: PASS (start).**
```
$ curl -s 'http://127.0.0.1:3000/en?x=1' | grep -oE '<a [^>]*hrefLang="he"[^>]*>'   -> ... href="/"      (prerendered fallback, expected)
$ "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --virtual-time-budget=5000 --dump-dom URL | grep -oE '<a [^>]*hreflang="[a-z]+"[^>]*>'
/en?x=1       -> <a hreflang="he" lang="he" ... href="/?x=1">
/?x=1&y=2     -> <a hreflang="en" lang="en" ... href="/en?x=1&amp;y=2">
/en?q=%D7%90  -> <a hreflang="he" lang="he" ... href="/?q=%D7%90">
/en           -> href="/"        /  -> href="/en"
```
Click, in the browser pane on `http://127.0.0.1:3000/en?x=1`: `a[hreflang=he]` had `href="/?x=1"`, `.click()` landed on `http://127.0.0.1:3000/?x=1` with `{"lang":"he","dir":"rtl","h1":"ברוכים הבאים"}`.
(The headless run printed nothing the first time because my grep was `hrefLang`; the DOM attribute is lowercase.)

**AC13: PASS (start).** Switch geometry via CDP device emulation (390 x 844, mobile, scale 2, headless Chrome), `scrollWidth` equals `innerWidth` (390) on all four:
```
/en?x=1 : href=/?x=1,   text=עברית,   rect x=313.4 y=12 w=60.6 h=44
/en     : href=/,       text=עברית,   rect x=313.4 y=12 w=60.6 h=44
/?x=1   : href=/en?x=1, text=English, rect x=16    y=12 w=73.8 h=44
/       : href=/en,     text=English, rect x=16    y=12 w=73.8 h=44
```
Same text and rect with and without the query: no shift. Switch at the inline end (right in LTR, left in RTL). Screenshots (mine, in `tasks/evidence/T015/`; the builder's files are left in place):
- `verifier-en-query-1280.png`, `verifier-he-query-1280.png` (1280 px, `/en?x=1` and `/?x=1`)
- `verifier-en-query-390.png`, `verifier-he-query-390.png`, `verifier-en-plain-390.png`, `verifier-he-plain-390.png` (true 390 px via CDP; plain `--window-size=390` renders at about 500 px and crops, so I did not use that)
- `verifier-he-robots-1280.png` (`/robots.txt`: Hebrew RTL not-found, styled, switch on the left, "חזרה לדף הבית" link)
- `verifier-en-malformed-1280.png` (`/en/%ZZ`: English LTR not-found, switch labelled עברית on the right)

**AC14: PASS.**
```
$ pnpm --filter @aibos/web exec vitest run --reporter=verbose > vitest.log ; echo exit=$?   -> exit=0
$ grep -c ENVIRONMENT_FALLBACK vitest.log   -> 0
$ grep -c '^stderr |' vitest.log            -> 0
 Test Files  11 passed (11)
      Tests  93 passed (93)
```
The "remove `timeZone`, a states test fails" scratch check is in the builder's log (build-log decision 6); I did not repeat it, as I may not edit code.

**AC15: PASS.**
```
$ git diff main -- apps/web/messages | wc -l      -> 0
$ pnpm --filter @aibos/web exec eslint . ; echo exit=$?   -> exit=0
```

**AC16: PASS.** `grep -n -i 'bare' apps/web/README.md` prints nothing (no "bare 404 shell"). The README describes the malformed-URL rewrite, the static-file early return, `dynamicParams = false` (line 78 onward, including the whole-route-tree caveat) and the switch's Suspense fallback (line 93).

**AC17: PASS.**
```
$ /usr/bin/make verify ; echo exit=$?      -> exit=0
== doctor == ... == lint == (ruff: All checks passed!) == typecheck == (tsc, mypy clean)
== test ==       112 passed (api); api-contracts 2, ui 7, web 93 (11 files)
== secrets ==    no leaks found
== integration ==       SKIP integration - not implemented yet, delivered by T014
== tenant isolation ==  SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==    in sync (openapi.json, src/schema.ts)
== LLM replay ==        SKIP LLM replay - not implemented yet, delivered by T104
RESULT: pass
```
Docker/`make up` were not started; no stage that ran needs them. The three SKIP stages are skips, not passes.

**Review fix (header trust): PASS (start).**
```
$ curl -s -H 'x-next-intl-locale: en' http://127.0.0.1:3000/robots.txt | grep -oE '<html[^>]*>'   -> <html lang="he" dir="rtl">
$ curl -s -H 'x-next-intl-locale: en' http://127.0.0.1:3000/%ZZ        | grep -oE '<html[^>]*>'   -> <html lang="he" dir="rtl">
```

**Extras (not in the brief), start server:**
1. Queries and edge forms. `/%ZZ?a=1` gives HE. `/en/%ZZ?x=%ZZ` gives EN. `/en?x=%ZZ` gives 200 English (a malformed query is fine). `/%25ZZ` gives HE. `/%C0%AE%C0%AE/x` gives HE. `/en/` gives 308. A 9 KB path of 3000 repeated `%ZZ` gives 404. `/EN/%ZZ` and `/ROBOTS.TXT` give HE (locale and extension matching are case-sensitive, as the UX note said). All have `next_error=0`.
2. A `public/` file deleted under a running server. `/t015-check.txt` answered **500** until the server was restarted, then HE. This is Next's startup list of public files and happens without T015's code on the path; it only matters if someone deletes a public file in production without a restart. Not an AC failure.
3. Odd but not in scope: `/%00` answers 200 with the Hebrew home page (`x-middleware-rewrite: /he/`). The NUL is decoded and next-intl treats the path as `/`. I did not compare with `main`; flagging in case the owner wants NUL paths to 404.

Definition-of-done lines not met (at the verifier stage; the lines marked "orchestrator" belong to later stages):
- Pull request merged with green CI, board row `done`, Outcome section: not yet (orchestrator).
- "ux-reviewer findings closed": the review's three UX items are notes with no change; no blocker, major or minor is open. Met.
- All other lines that apply to a `ui` task are met: acceptance criteria evidenced above; `make verify` pass; tests added (`proxy.test.ts`, `proxy-paths.test.ts`, `proxy-host.test.ts`, `switch-href.test.ts`, states test hardened); review panel ran one round with every minor fixed in 1ee6ce8; no secrets (`make secrets` clean); docs updated (README, `docs/references/web-i18n-rtl.md`); no new strings; Hebrew RTL and English at 1280 and 390 px with screenshots; keyboard-focus ring not confirmed in a real browser (UX note 1, unchanged: the classes include `focus-visible:ring-3`). Empty, loading and error states: the not-found page is the error state, there is no other state on these pages.
- Not run by me: the "scratch removal of `timeZone` fails a test" step of AC14 (builder log only) and a repeat of the dev `MaxListenersExceededWarning` count.

## Outcome — written by the orchestrator

Draft by the T015 task session. The orchestrator owns `tasks/BOARD.md` and `HANDOFF.md`, merges
and fills "Merged as".

- Merged as: squash of pull request #14. The orchestrator merged `origin/main` (T014, docs #11)
  in first and applied the board and handoff lines above (T018 row; T007 and T013 notes on their
  board rows).
- Follow-up tasks created — **proposed**, not yet on the board (next free ID was T018 when this
  was written):
  - Proposed row:
    `| T018 | Web follow-ups from T015: \`/%00\` (NUL) serves the Hebrew home with 200, decide 404 (not compared with main); \`global-not-found.tsx\` imports \`LOCALE_HEADER\` from \`proxy-paths.ts\` instead of the literal | \`ui\` | T015 | \`apps/web\` | todo |`
  - Into **T007's brief** (no new row): the session refresh goes after the proxy's early returns
    and must be safe to run twice (the proxy runs twice for `/robots.txt`-style paths); the
    refresh is a convenience, not the auth gate — every protected page and route handler checks
    the session on the server (Security #2).
  - Into **T013's brief** (no new row): a Playwright check that the language switch shows a
    visible focus ring on Tab (UI/UX note 1; not confirmed with synthetic keys).
- Proposed `HANDOFF.md` lines:
  - T015 done: malformed URLs (`/%ZZ`) and proxy-skipped paths (`/robots.txt`, `/en/x.json`) get
    the localized not-found page (404, right `lang`/`dir`) on dev and start; the language switch
    keeps the query string (after hydration under `next start`); web unit tests run without
    next-intl warnings and fail on any.
  - Gotchas for later tasks: `dynamicParams = false` in `[locale]/layout.tsx` applies to the
    whole `[locale]` tree and is incompatible with `cacheComponents`; the proxy now runs (and
    returns early) on static-file paths.
- Docs, rules or skills changed because of what we learned: `apps/web/README.md` ("Routing
  details worth knowing") and two Gotchas lines in `docs/references/web-i18n-rtl.md`.
