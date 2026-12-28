---
id: T038
title: No page can be framed by another site; odd URL spellings (`/EN/`, `/%65n/`) get the 404 in the right language; the language switch drops an unsafe `next`
group: phase-0
track: full
tags: security, ui
depends: T024, T028, T031 (all merged)
touches:
status: done
lane:
branch: task/T038-web-proxy-hardening
pr: 168
done: 2026-12-17
waits:
spend:
---
# T038 — Web proxy hardening: no framing, one language for odd spellings, a safe language switch

| | |
|---|---|
| Phase | Before the pilot (`tasks/BEFORE_PILOT.md`, merged T038 + T054 + T031 N1), taken now by the owner's choice |
| Track | `full` |
| Tags | `security` `ui` |
| Depends on | T024, T028, T031 (all merged) |
| Branch | `task/T038-web-proxy-hardening` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
No web page can be framed by another site (sign-in first), odd URL spellings get the 404 in next-intl's language, and the
language switch never carries a hostile `?next=`: the T024/T028/T031 notes, closed before real owners sign in (pilot).

### In scope
- **Framing.** `Content-Security-Policy: frame-ancestors 'none'` and `X-Frame-Options: DENY` on every response, set once
  in `apps/web/next.config.ts` `headers()` (`source: "/:path*"`). Why there and not in `proxy.ts` (source reading, Next
  16.4.6 under `apps/web/node_modules/next/dist/`): `server/lib/router-utils/resolve-routes.js` puts the header routes
  before redirects and the proxy (`calculateRoutes`, l.49-62), collects their values in `resHeaders` (l.545-566), returns
  them with the proxy's rewrite, `next` and redirect (l.442-525); `server/lib/router-server.js` l.447-451 sets them on
  every response (redirect, `public/` file, `/_next/` asset, render, 404). The proxy (rejected) misses `/_next/`, `/api/`
  and Next's 308s, and has four exits to remember. next-intl's plugin keeps `headers` (`plugin.cjs`, `getNextConfig`).
  Accepted gap: Next's repeated-slash 308 (`/en//sign-in`) returns before any header route (`resolve-routes.js`
  l.106-113); its target carries the headers.
- **404 language from the decoded path.** The language the proxy picks for its own 404s (malformed rewrite, static-file
  early return) follows next-intl: the first segment decoded with `decodeURI` and compared case-insensitively
  (`next-intl/dist/esm/development/middleware/middleware.js` l.15, `utils.js` l.97-103 and l.197). So `/%65n/sign-in%20`,
  `/EN/sign-in%20`, `/En/%ZZ`, `/EN/x.json` give the English 404. T028's "path checks use the decoded form".
- **Dot segments: pin and document, no code path** (pending owner Q1). `request.nextUrl` is built with the WHATWG parser
  (`server/web/adapter.js` l.114 `new NextURL`, `server/web/next-url.js` `parseURL`), which resolves `.`, `..`, `%2e`,
  `.%2E`, `%2e%2e` before the proxy runs; Next's routing does the same (`shared/lib/router/utils/parse-relative-url.js`),
  and `server/next-server.js` `runMiddleware` (l.1157-1164) hands the proxy no raw path. So `/en/%2e%2e/sign-in` is
  `/sign-in` (Hebrew is right: `..` removes `en`); `/en/x/../sign-in` is `/en/sign-in`: not a differential (T024).
- **Language switch.** `switchHref` (`src/i18n/switch-href.ts`, used by `src/components/locale-switch.tsx`) keeps a `next`
  only when there is exactly one and `safeNextPath(value) === value` (`src/auth/next-path.ts`); otherwise every `next` is
  dropped (the page then uses its default). Every other parameter is kept, in order.
- README "Routing details", the `proxy.ts` header comment, and `docs/references/web-i18n-rtl.md` (Gotchas) say the above.

### Out of scope
- T086; any other CSP directive or header; API/worker/database; a redirect or 404 for dot segments or `/%65n/` (Q1);
  the raw-path callback branches (safe direction); no new strings, components or screens. `Makefile`, `scripts/`, root
  files, `gotchas.md`, `BOARD.md`, `HANDOFF.md`, `BEFORE_PILOT.md`: proposed lines go in the Outcome draft.

### Acceptance criteria
1. `src/next-config.test.ts`: `await config.headers()` is one rule, `/:path*`, exactly `frame-ancestors 'none'` and `DENY`.
2. On `next start` (`curl -s --path-as-is -D -`), each header appears exactly once on: `/sign-in` (next-intl rewrite),
   `/en/sign-in` (`next`), `/he/sign-in` (307), `/en/sign-in%20` (malformed rewrite, 404), `/robots.txt` and `/en/x.json`
   (static early return), `/auth/recovery` (callback branch), `/en/sign-in/` (Next's trailing-slash 308), `/nothing`
   (404), `/api/x` and a real `/_next/static/...` file (outside the proxy). `/en//sign-in` is recorded with neither.
3. `tests/e2e/urls.spec.ts` (`request.get`, `maxRedirects: 0`) asserts both headers on `/sign-in`, `/en/sign-in`,
   `/he/sign-in`, `/en/sign-in%20` and `/en/x.json`; and in Chromium a page on another origin (served by `page.route`)
   that frames `/sign-in` and `/en/sign-in` shows no sign-in heading inside the frame. Existing e2e stay green.
4. `proxy-paths.test.ts`: the malformed rewrite's locale is `en` for `/%65n/sign-in%20`, `/EN/sign-in%20`, `/En/%ZZ`,
   `/%65N/%00`, `/EN/%E2%80%A8`; `he` for `/%ZZ/sign-in%20`, `/en%2Fsign-in`, `/eng/sign-in%20`, `/%2565n/sign-in%20`,
   `/sign-in%20`. Targets start with `/<locale>/`, escape every `%`, give `null` again; T018/T024 rows unchanged.
5. `proxy.test.ts`: the static-file branch sets `x-next-intl-locale: en` for `/EN/x.json` and `/%65n/x.json`, `he` for
   `/x.json`; `localeFromPathname` (used by `global-error`) is unchanged.
6. `proxy.test.ts`: for `/en/%2e%2e/sign-in`, `/he/%2e%2e/sign-in`, `/%2e%2e/sign-in`, `/en/.%2E/sign-in`,
   `/en/x/../sign-in`, `/en/x/%2e%2e/sign-in`, `/en/%2e/sign-in`, the `NextRequest` next-intl receives has the resolved
   `nextUrl.pathname` (`/sign-in` ×4, `/en/sign-in` ×3), with no `.`/`..` segment after `decodeURI`.
7. Curl on `next start`: `/%65n/sign-in%20`, `/EN/sign-in%20`, `/En/%ZZ` are 404 `lang="en" dir="ltr"` "Page not found";
   `/%65n/sign-in` 200 English; `/EN/sign-in` 307 to `/en/sign-in`; the three `%2e%2e` spellings 200 Hebrew sign-in;
   T024's `curl-after-start.txt` list re-run gives the same status and language on every other row.
8. `switch-href.test.ts`: kept: `next=%2Faccount`, `next=%2Fbusinesses%2Fx`; dropped: `%2F%2Fevil.example`,
   `https%3A%2F%2Fevil.example`, `%2F.%2F%2Fevil.example`, `%2F%5Cevil`, empty `next=`, two `next` values;
   `error=link&next=%2F%2Fevil.example` → `?error=link`; the existing rows (no `next`) are byte-identical.
9. In a real browser (e2e or the verifier): on `/sign-in?next=//evil.example` and `/sign-up?next=//evil.example` the
   switch's `href` is `/en/sign-in` / `/en/sign-up`; with `next=/businesses` it keeps it. Both directions, Hebrew first.
10. `make verify` stages that need no stack (lint, typecheck, test, build) pass locally; CI `verify` and `e2e` green.

### Files likely touched
- `apps/web/next.config.ts`, `apps/web/src/next-config.test.ts`
- `apps/web/src/proxy.ts`, `apps/web/src/proxy-paths.ts`, `apps/web/src/proxy.test.ts`, `apps/web/src/proxy-paths.test.ts`
- `apps/web/src/i18n/switch-href.ts`, `.../switch-href.test.ts`, `apps/web/src/components/locale-switch.tsx` (comment)
- `tests/e2e/urls.spec.ts`, `apps/web/README.md`, `docs/references/web-i18n-rtl.md`, `tasks/evidence/T038/`

### Tests
- Unit (vitest): AC 1, 4, 5, 6, 8; bug-first, AC 4/5/8 fail on `main` (save it). Order: framing, 404 locale, switch, docs.
- E2E (Playwright, CI `e2e` leg): AC 3, 9. Do not send dot segments with `request.get` (its URL parser may resolve them).
- Evidence (no Docker here: no `make up`, `make e2e`, full `make verify`): `pnpm --filter @aibos/web build`, then
  `next start -H 127.0.0.1 -p <free port>` alone, `curl --path-as-is` into `tasks/evidence/T038/curl-*.txt` (AC 2, 7, before
  and after), and a scratch Playwright script for the frame and the switch (AC 3, 9) with screenshots; stop servers by PID.

### Review panel
`reviewer` (always) · `security-reviewer` (`security`: edge headers, path handling, the `next` redirect) ·
`qa-reviewer` (`security`: each AC tested at the right layer; the frame check fails without the headers) ·
`ux-reviewer` (full-track `ui`: the 404's language and the switch on sign-in/sign-up, Hebrew RTL and English).

### Risks, invariants and what to read first
- `frame-ancestors 'none'` forbids every embed (no `<iframe>` in `apps/web/src`, none in the product plan); a future
  embeddable page needs its own rule. T024 rules hold: rewrite targets start with `/he/` or `/en/` on the same origin
  and are safe to run twice. Hebrew stays the default (invariant 14). The switch keeps other queries (`keepDraft`).
- Read: T024 (Decisions, Security review), T028 Security #9, T031 N1, `apps/web/README.md` "Routing details",
  `docs/process/gotchas.md` l.133-137, `docs/references/web-i18n-rtl.md`, `playwright.md`, `docs/design/README.md`
  ("Sign-in frame"; no screen is drawn for sign-in, sign-up or the 404; only link targets and the 404's language change).

### Questions for the owner
- **Q1 (dot segments and `/%65n/`).** Options: A keep the RFC-correct page, pin it with tests and docs (no redirect, no
  404); B redirect to the canonical spelling; C the localized 404. **Recommendation: A.** Browsers resolve dot segments
  before sending, the page served is the right one, and the proxy never sees the raw path (B and C need Next internals or
  a hosting-proxy rule, out of this task). Work starts around it; if B or C, AC 6-7 are re-planned.
- **Q2 (switch).** Drop an unsafe `next` (recommended) rather than replace it with `/businesses`: same landing, cleaner link.

### Owner approval
Needed? yes (`security`) · Given on: 2026-12-17 (relayed by the orchestrator: approved as written; Q1 A; Q2 drop an unsafe `next`; AC5 stays)

---

## Build log — written by `builder`

Built on `task/T038-web-proxy-hardening` (Node 24 from `/opt/node24`; no Docker, so no `make e2e`/`make verify`/`make up`).
- **AC1** `next.config.ts` `headers()`: one rule `/:path*` with `frame-ancestors 'none'` and `DENY`; `next-config.test.ts` pins it.
- **AC4/5** `localeFromRawPath` in `proxy-paths.ts` (first segment, `decodeURI`, case-insensitive; only that segment is
  decoded so `/En/%ZZ` is English). Used by `malformedPathRewrite` and the static-file branch of `proxy.ts`; `localeFromPathname` unchanged.
- **AC6** Dot-segment rows pass on unchanged code (pinned, no code path, Q1 A). **AC8** `switchHref` drops an unsafe or repeated `next` (Q2).
- **AC2/7/3/9** curl on `next start` (before = main 6ceab22, after = branch) in `tasks/evidence/T038/curl-*.txt`; scratch Playwright frame/switch
  screenshots and hrefs there too. T024's list re-run: 75 rows, 0 differences (`curl-t024-rerun-after.txt`).
- Docs: README "Routing details", `proxy.ts` comment, `web-i18n-rtl.md` Gotchas, `locale-switch.tsx` comment.
Deviations and findings:
- AC2 said `/en/sign-in/` (trailing-slash 308) carries both headers: measured, it does NOT (internal priority redirect returns before the
  header routes, like `/en//sign-in`). Short text body and `Refresh`, target has both. Documented as a second accepted gap; the e2e does not assert it.
- AC3 frame test: `page.route`-served pages cannot frame a loopback page at all (`ERR_BLOCKED_BY_LOCAL_NETWORK_ACCESS_CHECKS`, headers or not), so the
  test would pass without the headers. The spec serves the framing page from a `node:http` server on a free loopback port instead (before: heading
  inside the frame; after: `ERR_BLOCKED_BY_RESPONSE`, no heading).
- The e2e `urls.spec.ts` was also run locally (24 passed) with a scratch config against `next start` only (browser path override; no API); `make e2e` in CI is still to run.
Commands (all exit 0): `pnpm exec eslint --max-warnings 0 .`; `pnpm exec prettier --check .`; `pnpm -r run typecheck`; `pnpm exec tsc -p tests/e2e`;
`pnpm -r run test` (web 169 files, 4900 tests passed; ui 278); `pnpm --filter @aibos/web build` (ok, before docs/comment-only edits); unit-before.txt: 31 failed, 324 passed on unchanged code (18 behavioural, 13 `localeFromRawPath is not a function` for the new helper).
Not run: `make imports`/pytest/mypy (uv 0.11.32 here, repo pins 0.12.16; no Python touched), `make e2e`, `make verify`, `make contracts` (no route changed).
Fix pass (review minors R1/S1, Q1-Q4, review screenshots): comments and docs name Next's internal 308s (repeated/trailing slash, `/en/sign-in/.`, `/api/x/`) as carrying neither header; the AC6 comment no longer claims server-path coverage; e2e header test extended (`/nothing`, `/auth/recovery`, `/api/x`, a `/_next/static` file; 28 pass locally); the frame tests were run red with `headers()` removed (`e2e-frame-red.txt`, 11 of 11 failed) and the config restored; review screenshots cut from 4.6 MB to 664 KB.
Open: none for the owner. Outcome draft: add "trailing-slash 308 has no framing headers" to the accepted gap note if a gotchas line is wanted.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | minor | `apps/web/next.config.ts:40-46`, `apps/web/src/proxy.ts:54-56` | The second accepted gap is not in the code comments. `next.config.ts` says the headers are on "Next's own redirects" and that "The one gap" is the repeated-slash 308. `proxy.ts` says they "reach every response". The builder measured that the trailing-slash 308 has neither header too, and the README, `web-i18n-rtl.md` and the build log all name two gaps. Fix: in `next.config.ts`, name both 308s (`/en//sign-in`, `/en/sign-in/`) and drop "Next's own redirects" from the covered list; in `proxy.ts`, write "every response but Next's two 308s". | `curl -s --path-as-is -D - http://127.0.0.1:<port>/en/sign-in/` on `next start` gives a 308 with `csp=0 xfo=0` (`tasks/evidence/T038/curl-ac2-after.txt`, row `/en/sign-in/`). The comment above `headers()` says this response has them. | fixed in 56b2ff4 |

What I checked and found sound:
- **AC1, 4, 5, 6, 8.** Each has a unit test. I ran the four changed test files: 355 passed. `unit-before.txt` shows that the AC 1/4/5/8 rows fail on `main`.
- **`localeFromRawPath` against next-intl 4.16.2.** I compared it with next-intl's own code: `decodePathname` in `utils.js`, which protects `%25`, and the prefix match, which uses `toLowerCase`. The two agree on `%2565n`, `en%2F`, `eng`, `en%20` and `%ZZ`. The rewrite target still starts with `/<locale>/` and escapes every `%`, and the T018/T024 rows are unchanged (the diff only adds rows).
- **`switchHref`.** `search` always comes from `useSearchParams().toString()`, so writing the query string back out does not change how the other parameters are encoded. A `next` that is missing returns the query byte for byte. A repeated or empty `next` is dropped.
- **AC9 e2e.** The sign-in and sign-up pages await `searchParams` and `cacheComponents` is off. So the server-rendered link already has the query, and the href assertions would fail without the fix (they do not pass on the Suspense fallback).
- **AC3 e2e.** The frame test's real guard is `frame.url() !== target`: it fails without the headers. The heading `toHaveCount(0)` check alone would pass right away. The switch from a `page.route` page to a `node:http` framer is justified.
- **Rest of the brief.** No other CSP or XFO header and no `<iframe>` in `apps/web/src`. No new dependency, env var or string. Nothing outside the brief's file list beyond evidence. No full-track scope issue: the task is already on the full track.
- **Deviation from AC2.** The trailing-slash 308 has no headers (measured). It has no body and its target carries both headers, so it is not exploitable. The orchestrator should accept AC2 as amended.

Verdict: ready (0 blocker, 0 major, 1 minor).

### UX — `ux-reviewer`

Ran `next start` of the branch build (port 39211, no API) and drove it with Playwright at 390 and 1280 px; screenshots in
`tasks/evidence/T038/review/` (`404-*-{m,d}.png`, `switch-*-{m,d}.png`).

| # | Severity | Where | What is wrong | How to see it |
|---|---|---|---|---|
| | | | No blocker, major or minor found. | |

Checked, all as intended:
- **404 language.** `/%65n/sign-in%20`, `/EN/sign-in%20`, `/EN/x.json`, `/En/%ZZ`: 404, `lang="en" dir="ltr"`, "Page not found", Hebrew switch (`עברית` -> `/`), "Back to home" -> `/en`; header and layout mirror the Hebrew 404 correctly. `/sign-in%20`, `/x.json`, `/eng/sign-in%20`: `lang="he" dir="rtl"`, "הדף לא נמצא", switch `English` -> `/en`, home -> `/`. Brand right, switch left in RTL; reverse in LTR. No horizontal scroll at 390 or 1280 (scrollWidth = clientWidth), no clipped text.
- **Language switch.** On `/sign-in` and `/sign-up` with `next=//evil.example` the switch href is `/en/sign-in` / `/en/sign-up`; from `/en/...` it is `/sign-in` / `/sign-up`. `next=/businesses` is kept (`?next=%2Fbusinesses`) both ways. `error=link&next=%2F%2Fevil.example` -> `?error=link`. Matches `switch-hrefs.txt`. Link is 44 px tall at both widths; `lang` set to the target language.
- **Same-page behaviour.** What the switch drops is exactly what the page itself would replace with `/businesses` (`safeNextPath`), so after switching the user lands where they would have landed anyway; nothing visible changes for a normal user.
- No new strings, components or screens.

| # | Severity | Note |
|---|---|---|
| N1 | note (owner) | The 404 is not offered in the "other" language by URL spelling: `/eng/...` stays Hebrew by design (same as next-intl). Fine. |

Verdict: ready.

### Tests — `qa-reviewer`

Checked: the whole test diff; the four unit files run (355 passed); `unit-before.txt` (31 red on unchanged code); the e2e spec
against `playwright.config.ts` (project `chromium`, `testMatch *.spec.ts`, so the new tests are collected; vitest picks up the
unit files); `frame-before-_sign-in.png` (full sign-in form inside the frame with no headers) and `frame-check.txt` (after:
`ERR_BLOCKED_BY_RESPONSE`, `chrome-error://chromewebdata/`, 0 headings). CI for 2cd45cf was still `in_progress` (gate e2e
included) when I looked: not counted as a pass. No blockers, no majors.

AC map: AC1 `next-config.test.ts` (red before). AC2 curl evidence only, partly echoed by the e2e header test. AC3 e2e header
test (5 paths, each header exactly once via `headersArray`) and frame test. AC4 `proxy-paths.test.ts` (5 `en` rows red
before; `he` and "null again" rows green before and after, as they should). AC5 `proxy.test.ts` (3 `en` rows red before).
AC6 `proxy.test.ts` (green before, by design). AC7 curl plus e2e 404 rows. AC8 `switch-href.test.ts` (9 red before).
AC9 e2e switch test (both pages, both directions, Hebrew first). AC10 CI.

The frame test is sound in CI. The framing page is a `node:http` server on `127.0.0.1:<ephemeral>`: another origin (port) than
`webUrl`, and loopback framing loopback is not a Local Network Access crossing, so it does not depend on the `page.route`
quirk. It needs only the web server the config already starts, and an ephemeral port cannot collide with the config's fixed
ones. Without the headers the frame loads `webUrl + path`, so `frame.url() !== webUrl + path` goes red even if the heading
count is read too early (`toHaveCount(0)` passes at once on an empty frame; the URL check does not). `other.close` is in
`finally`. Same pinned Chromium as the rest of the suite.

| # | Severity | Where | What is weak | Input that slips through | Status |
|---|---|---|---|---|---|
| Q1 | minor | `proxy.test.ts` AC6 rows (comment "If a Next upgrade stops resolving them, this fails"); `urls.spec.ts` `/en/%2e%2e/sign-in` | The pin builds `new NextRequest(url)` itself, so it pins Node's WHATWG parser and `NextRequest`, not Next's server path (`adapter.js` building `NextURL`, `runMiddleware` handing the proxy a raw path), which the brief names as what to watch on upgrade. The e2e row cannot help: Chromium resolves the dots before it sends, so the server never sees one. The only check of the real pipeline is the curl evidence, once. | A Next upgrade that hands the proxy the raw path: unit and e2e stay green. Effect is the safe direction (another page, not a bypass), so minor. Fix: say in the comment it pins the parser only, or add one e2e case that sends the raw path with `node:http` (no normalisation) and expects the 200 Hebrew sign-in. | fixed in 23ec3a6 |
| Q2 | minor | `tests/e2e/urls.spec.ts:120`, `evidence/T038/frame-check.txt` | The committed frame spec was run only on the branch (24 passed). The "red without headers" proof is a scratch script and screenshots; `frame-check.txt` holds only the after lines. By reading, the spec goes red, but it was not run so. | Someone weakening the spec later (back to `page.route`, say) with no red run to compare. Cheap: run the spec once with `headers()` removed (scratch config), save the failure in `evidence/T038/`. | fixed in 062f59b |
| Q3 | minor | `tests/e2e/urls.spec.ts:100` | AC2's 11 paths are curl evidence only; the e2e header test covers AC3's 5. `/nothing`, `/auth/recovery`, `/api/x` and a `/_next/` file, the reason for `headers()` over the proxy, have no automated check; the unit test pins the config, not that Next still applies it there. | A Next upgrade that stops applying header routes to `/_next/` or `/api/` (low clickjacking value, hence minor). Two more paths in the existing `for` list would cover it. | fixed in 062f59b |
| Q4 | note | `unit-before.txt` | 13 of the 31 red rows are `TypeError: localeFromRawPath is not a function`, not a wrong answer. The behavioural red is the 5 `malformedPathRewrite` rows and 3 `proxy.test` rows (right reason). Nothing is lost; "31 failed" just overstates what was shown red. | None. | fixed in 5ef64cd |

Not findings, checked: the `/en/sign-in/` and `/en//sign-in` 308s carry no headers: documented, not asserted. The switch e2e
cannot pass on the Suspense fallback (`search=""`): `/sign-in` is rendered per request (`urls.spec.ts:89`), so the first render
has the real query. `switch-href.test.ts` rows (extra `next`, empty `next`, `%2F.%2F`, `\`, scheme, order of other parameters,
both directions) would go red if `values.length === 1`, the `safeNextPath` equality or the `delete` were removed.

Verdict: ready (3 minors, 1 note; none needs to block the merge). Count the frame test as passing in CI only once the `e2e` leg is green.

### Security — `security-reviewer`

| # | Severity | Where | Attack / problem | Fix direction | Status |
|---|---|---|---|---|---|
| S1 | minor | `apps/web/next.config.ts:44-46`; `apps/web/README.md` "No page can be framed" | The comment says Next's own redirects carry the headers and the repeated-slash 308 is "the one gap". Measured on `next start` (16.4.6), at least four internal 308s carry neither header: `/en/sign-in/`, `/en//sign-in`, `/en/sign-in/.` and `/api/`. The README says they "have no body", but each one has a text body (the target path) and `Refresh: 0;url=<target>`. This cannot be exploited: the framed navigation follows the redirect to a page that has both headers. A later reviewer who trusts the comment could still miss a real gap. | Change the comment to match the README: the internal 308s (trailing slash, repeated slash or backslash) return before the header routes. Change "no body" to "a text body and a `Refresh` to the target, which has both headers". | fixed in 56b2ff4 |
| S2 | note | `apps/web/src/i18n/switch-href.ts` | The switch is defence in depth: `sign-in`/`sign-up` pages, `actions.ts`, `code-actions.ts` and `google-actions.ts` each run `safeNextPath` on the server, and an array becomes the default. No bypass of the switch was found (see below). | none | — |

What I tested, with no stack (the `next build` in `apps/web/.next`, `next start -H 127.0.0.1 -p 3157`, `curl --path-as-is`, server stopped by PID):
- **Headers on every response.** I checked `routes-manifest.json`. It has one header rule, `/:path*`, whose regex matches every path without an empty segment, and `path-match` does not decode, so `%ZZ` cannot make the match throw. Each of these had exactly one CSP and one XFO header: `/`, `/en`, `/he` (307), `/sign-in`, `/%ZZ`, `/en/%ZZ`, `/%E0%A4%A`, `/en/sign-in%00`, `/en/sign-in%E2%80%A8`, `/en/sign-in;x`, `/en/%5Cevil`, `/%2F%2Fevil.example`, `/../../etc/passwd`, `/favicon.ico`, `/_next/image`, `/_next/static/<missing>`, `/_next/data/...`, `/_vercel/x`, `/trpc/x`, `/.well-known/x`, `/en/auth/google` (307), `/auth/google-calendar` (303), `/en/businesses`, `RSC: 1`, `HEAD`, `OPTIONS`, a POST with a fake `Next-Action` (400), and a request carrying a forged `x-middleware-subrequest`. The only responses without them are the internal 308s in S1.
- **Rewrite target.** `localeFromRawPath` can return only `he` or `en`. `malformedPathRewrite` builds its target from `/${locale}` plus the raw path (which starts with `/`), or from a path whose first segment is exactly a locale, and then escapes every `%`. The target therefore always starts with `/he/` or `/en/`, and running it a second time gives `null`. A spoofed `Host: evil.example`, `X-Forwarded-Host` and a client `x-next-intl-locale` on `/en/sign-in%20`, `/%65n/x%00`, `/EN/x.json` and `/%2565n/sign-in%20` still gave a local 404 in the language the URL asks for. The server made no outbound fetch.
- **The switch's `next`.** I ran `safeSearch` and `safeNextPath`, copied verbatim, against: an encoded `//`, an encoded key (`ne%78t`), `%5C`, `%0A`, `%09`, U+2028, a double-encoded `%252F`, a fullwidth `／／`, `/./evil`, `/.evil`, a `+` (space), a duplicate `next`, a `;` separator, a `#` inside the value, a bare `next`, and a leading `?`. Every one is dropped. Only exact plain paths such as `/` and `/a` are kept, and other parameters keep their order. Server and client parse the query with the same `URLSearchParams`, so no parser differential remains.
- **Evidence.** `curl-ac2-after.txt` and `frame-check.txt` match what I measured. The e2e frame test uses a real loopback server on another port, so it would fail if the headers were removed.

Verdict: ready. No blocker and no major. S1 is a documentation correction.

---

## Verification — written by `verifier`

Commit b24999c, Node 24, no Docker. Everything below was run by the verifier; files in `tasks/evidence/T038/verify/` (`V/`).
`next build` of apps/web, then `next start -H 127.0.0.1 -p 38417` alone (no API), stopped by PID afterwards.

| AC | Result | Command and proof |
|---|---|---|
| 1 | pass | `cd apps/web && pnpm exec vitest run src/next-config.test.ts src/proxy-paths.test.ts src/proxy.test.ts src/i18n/switch-href.test.ts --reporter=verbose` -> `Test Files 4 passed, Tests 355 passed` (`V/unit-ac1-4-5-6-8.txt`; AC1 rows in it) |
| 2 | pass (amended) | `curl -s --path-as-is -D -` per path (`V/curl-ac2.txt`): `/sign-in` 200, `/en/sign-in` 200, `/he/sign-in` 307, `/en/sign-in%20` 404, `/robots.txt` 404, `/en/x.json` 404, `/auth/recovery` 307, `/nothing` 404, `/api/x` 404, `/_next/static/chunks/03hlegw91d3_x.js` 200: each `csp=1 xfo=1`, values `frame-ancestors 'none'` and `DENY`. The four internal 308s `/en//sign-in`, `/en/sign-in/`, `/en/sign-in/.`, `/api/x/`: `csp=0 xfo=0`; their targets (`/en/sign-in` 200, `/api/x` 404) `csp=1 xfo=1` (`V/curl-ac7.txt`, top block). Matches the accepted amendment. |
| 3 | pass | `E2E_WEB_PORT=38417 playwright test -c <scratch config: no webServer, chromium executablePath /opt/pw-browsers/chromium> ` of `tests/e2e/urls.spec.ts` -> `28 passed` (`V/e2e-urls-spec.txt`; rows 12-22 headers and frames). Independent scratch script (`V/scratch-frame-switch.txt`, `V/frame-blocked-sign-in.png`): a `node:http` page on another loopback origin frames `/sign-in`, `/en/sign-in`, `/sign-up`: frame ends at `chrome-error://chromewebdata/`, 0 inputs (the 1 `h1` is Chrome's error page). The red-without-headers run is the builder's (`tasks/evidence/T038/e2e-frame-red.txt`); I did not repeat it. |
| 4 | pass | in the 355 above (`proxy-paths.test.ts` rows) |
| 5 | pass | in the 355 above (`proxy.test.ts` static-file rows) |
| 6 | pass | in the 355 above (`proxy.test.ts` dot-segment rows). Server path as well: AC7 curl below. |
| 7 | pass | `V/curl-ac7.txt`: `/%65n/sign-in%20`, `/EN/sign-in%20`, `/En/%ZZ` 404 `lang="en" dir="ltr"` "Page not found"; `/%65n/sign-in` 200 English "Sign in to your account"; `/EN/sign-in` 307 `location: /en/sign-in`; `/en/%2e%2e/sign-in`, `/he/%2e%2e/sign-in`, `/%2e%2e/sign-in` (and `/en/.%2E/sign-in`) 200 `lang="he" dir="rtl"`; `/en/x/../sign-in` and `/en/%2e/sign-in` 200 English. T024 list re-run: all 72 single-hop rows of `tasks/evidence/T024/curl-after-start.txt` compared on status, lang/dir and h1: `DIFF=0` (`V/curl-t024-rerun.txt`); the 13 redirect-followed rows (first hop + final) identical (`V/curl-t024-redirects.txt`). The builder's "75 rows" count differs from my 72 + 13 = 85 parsed; nothing differs either way. |
| 8 | pass | in the 355 above (`switch-href.test.ts`) |
| 9 | pass | Browser, 12 pages (`V/scratch-frame-switch.txt`), Hebrew first: `/sign-in?next=//evil.example` href `/en/sign-in`; `/sign-up?next=//evil.example` `/en/sign-up`; `next=/businesses` kept on both (`/en/sign-in?next=%2Fbusinesses`, `/en/sign-up?next=%2Fbusinesses`); English side: `/en/sign-in?next=//evil.example` -> `/sign-in`, `/en/sign-up?...` -> `/sign-up`, safe next kept both ways. e2e rows 23-24 pass. Screenshot `V/switch-he-sign-in-390.png` (Hebrew RTL, 390 px). |
| 10 | partly verified | Local: `eslint --max-warnings 0 .` exit 0; `prettier --check .` clean; `pnpm -r run typecheck` and `tsc -p tests/e2e` exit 0 (`V/ac10-lint-typecheck.txt`); `pnpm -r run test` web 169 files, 4900 tests passed (`V/ac10-test.txt`); `pnpm --filter @aibos/web build` exit 0 (`V/ac10-build.txt`). CI for b24999c, REST at the time of writing: all ten `gate (...)` legs including `gate (e2e)` are `in_progress`, GitGuardian success. Not a pass yet. |

Two things the brief did not list:
- Odd switch inputs on `/sign-in`: `next=https://evil.example&error=link` -> `/en/sign-in?error=link`; `next=/a&next=/b` -> `/en/sign-in`; `next=/%5Cevil` -> `/en/sign-in`; `error=link&next=//evil.example&keepDraft=1` -> `/en/sign-in?error=link&keepDraft=1` (other params kept in order). All as intended.
- Framing `/sign-up` from another origin (not in the brief's list): blocked the same way. Also noted: `/en/sign-up` has two anchors with `href=/sign-up` matching my selector (the switch and presumably another link); both safe, no issue.

Not verified here (no Docker): `make verify` as a whole, `make e2e` (the other specs, the API-backed projects), `make imports`/pytest/mypy, and CI `verify`/`e2e` legs (still running). The AC3 "red without headers" run was not repeated by me. The unit "red on main" claim was not repeated (reviewer and builder files exist).

Result: 9 pass, AC10 partly (local stages pass, CI pending), 0 failed. Definition of done: lines needing CI (green `verify` and `e2e`) are not yet met; no other line failed that I could check.

---

## Outcome — written by the orchestrator

- Pull request: #168. No page can be framed (CSP `frame-ancestors 'none'` + `X-Frame-Options: DENY` from `next.config.ts`);
  the proxy's own 404s take next-intl's language for `/%65n/`, `/EN/` spellings; dot segments pinned (owner Q1 A); the
  language switch drops an unsafe `next` (Q2). Review: 0 blockers/majors, 5 minors fixed. Verifier: AC1-9 pass.
- Proposed board Done row: `| T038 | No page can be framed; odd URL spellings get the 404 in the right language; the language switch drops an unsafe next | 2026-12-17, pull request #168 |`
- Proposed `BEFORE_PILOT.md`: remove the T038 entry (all three parts done); nothing added.
- Proposed `HANDOFF.md` line: "T038 merged: framing headers on every web response from `next.config.ts` (Next's own 308s excepted; their targets have them)."
- Proposed `docs/process/gotchas.md` line: "Framing headers live in `next.config.ts` `headers()`; Next's own internal 308s (repeated or trailing slash, `/api/x/`) carry none, their targets do."
- Not verified here (no Docker): `make verify`, `make e2e`, `make imports`; CI's legs prove them.
